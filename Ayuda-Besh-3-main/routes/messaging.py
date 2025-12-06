# routes/messaging.py

from flask import Blueprint, request, jsonify
from lib.mongodb import get_database
from lib.decorators import token_required
from datetime import datetime
from bson.objectid import ObjectId

messaging_bp = Blueprint('messaging', __name__)

@messaging_bp.route('/send', methods=['POST'])
@token_required
def send_message():
    """Send a message between customer and provider"""
    try:
        db = get_database()
        data = request.get_json()
        
        # Validate input
        if not data:
            return jsonify({'error': 'Request body must be valid JSON'}), 400
        
        sender_id = ObjectId(request.current_user['user_id'])
        sender_role = request.current_user['role']
        recipient_id = data.get('recipient_id')
        message_text = data.get('message', '').strip()
        booking_id = data.get('booking_id')  # Optional: link message to a booking
        
        if not recipient_id:
            return jsonify({'error': 'recipient_id is required'}), 400
        
        if not message_text:
            return jsonify({'error': 'message is required'}), 400
        
        if len(message_text) > 2000:
            return jsonify({'error': 'Message must be 2000 characters or less'}), 400
        
        try:
            recipient_obj_id = ObjectId(recipient_id)
        except:
            return jsonify({'error': 'Invalid recipient_id'}), 400
        
        # Validate recipient exists
        recipient = db.users.find_one({'_id': recipient_obj_id})
        if not recipient:
            return jsonify({'error': 'Recipient not found'}), 404
        
        # Validate sender and recipient are different
        if sender_id == recipient_obj_id:
            return jsonify({'error': 'Cannot send message to yourself'}), 400
        
        # Validate roles: customer can message provider and vice versa
        recipient_role = recipient.get('role')
        if sender_role == 'customer' and recipient_role != 'provider':
            return jsonify({'error': 'Customers can only message providers'}), 403
        if sender_role == 'provider' and recipient_role != 'customer':
            return jsonify({'error': 'Providers can only message customers'}), 403
        
        # If booking_id is provided, validate it exists and involves both users
        booking_obj_id = None
        if booking_id:
            try:
                booking_obj_id = ObjectId(booking_id)
                booking = db.bookings.find_one({'_id': booking_obj_id})
                if not booking:
                    return jsonify({'error': 'Booking not found'}), 404
                
                # Verify both users are involved in the booking
                if sender_role == 'customer':
                    if booking['customer_id'] != sender_id or booking['provider_id'] != recipient_obj_id:
                        return jsonify({'error': 'Booking does not involve these users'}), 403
                else:  # provider
                    if booking['provider_id'] != sender_id or booking['customer_id'] != recipient_obj_id:
                        return jsonify({'error': 'Booking does not involve these users'}), 403
            except:
                return jsonify({'error': 'Invalid booking_id'}), 400
        
        # Get sender info
        sender = db.users.find_one({'_id': sender_id})
        sender_name = sender.get('fullName', 'Unknown') if sender else 'Unknown'
        
        # Create message document
        message_doc = {
            'sender_id': sender_id,
            'sender_name': sender_name,
            'sender_role': sender_role,
            'recipient_id': recipient_obj_id,
            'recipient_name': recipient.get('fullName', 'Unknown'),
            'recipient_role': recipient_role,
            'message': message_text,
            'booking_id': booking_obj_id,
            'read': False,
            'created_at': datetime.utcnow()
        }
        
        # Insert message
        result = db.messages.insert_one(message_doc)
        
        # Format response
        message_doc['_id'] = str(result.inserted_id)
        message_doc['sender_id'] = str(message_doc['sender_id'])
        message_doc['recipient_id'] = str(message_doc['recipient_id'])
        if message_doc.get('booking_id'):
            message_doc['booking_id'] = str(message_doc['booking_id'])
        message_doc['created_at'] = message_doc['created_at'].isoformat()
        
        return jsonify({
            'message': 'Message sent successfully',
            'message_id': str(result.inserted_id),
            'data': message_doc
        }), 201
        
    except Exception as e:
        print(f"Error sending message: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Failed to send message: {str(e)}'}), 500

@messaging_bp.route('/conversation/<other_user_id>', methods=['GET'])
@token_required
def get_conversation(other_user_id):
    """Get conversation history between current user and another user"""
    try:
        db = get_database()
        current_user_id = ObjectId(request.current_user['user_id'])
        current_role = request.current_user['role']
        
        try:
            other_user_obj_id = ObjectId(other_user_id)
        except:
            return jsonify({'error': 'Invalid user ID'}), 400
        
        # Validate other user exists
        other_user = db.users.find_one({'_id': other_user_obj_id})
        if not other_user:
            return jsonify({'error': 'User not found'}), 404
        
        # Get query parameters
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 50))
        skip = (page - 1) * limit
        booking_id = request.args.get('booking_id')  # Optional: filter by booking
        
        # Build query: messages where current user is either sender or recipient
        query = {
            '$or': [
                {
                    'sender_id': current_user_id,
                    'recipient_id': other_user_obj_id
                },
                {
                    'sender_id': other_user_obj_id,
                    'recipient_id': current_user_id
                }
            ]
        }
        
        # Add booking filter if provided
        if booking_id:
            try:
                booking_obj_id = ObjectId(booking_id)
                query['booking_id'] = booking_obj_id
            except:
                return jsonify({'error': 'Invalid booking_id'}), 400
        
        # Get messages
        messages = list(db.messages.find(query).sort('created_at', 1).skip(skip).limit(limit))
        
        # Mark messages as read where current user is recipient
        unread_ids = [msg['_id'] for msg in messages if msg['recipient_id'] == current_user_id and not msg.get('read', False)]
        if unread_ids:
            db.messages.update_many(
                {'_id': {'$in': unread_ids}},
                {'$set': {'read': True, 'read_at': datetime.utcnow()}}
            )
        
        # Format messages
        formatted_messages = []
        for msg in messages:
            formatted_messages.append({
                'message_id': str(msg['_id']),
                'sender_id': str(msg['sender_id']),
                'sender_name': msg.get('sender_name', 'Unknown'),
                'sender_role': msg.get('sender_role'),
                'recipient_id': str(msg['recipient_id']),
                'recipient_name': msg.get('recipient_name', 'Unknown'),
                'message': msg.get('message', ''),
                'booking_id': str(msg['booking_id']) if msg.get('booking_id') else None,
                'read': msg.get('read', False),
                'created_at': msg.get('created_at').isoformat() if msg.get('created_at') else None
            })
        
        # Get total count for pagination
        total_messages = db.messages.count_documents(query)
        
        return jsonify({
            'conversation_with': {
                'user_id': other_user_id,
                'name': other_user.get('fullName', 'Unknown'),
                'role': other_user.get('role')
            },
            'messages': formatted_messages,
            'pagination': {
                'page': page,
                'limit': limit,
                'total': total_messages,
                'has_more': (skip + limit) < total_messages
            }
        }), 200
        
    except Exception as e:
        print(f"Error fetching conversation: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Failed to fetch conversation: {str(e)}'}), 500

@messaging_bp.route('/conversations', methods=['GET'])
@token_required
def get_all_conversations():
    """Get all conversations for the current user (list of users they've messaged with)"""
    try:
        db = get_database()
        current_user_id = ObjectId(request.current_user['user_id'])
        
        # Get all unique users the current user has conversed with
        # Find all messages where current user is sender or recipient
        pipeline = [
            {
                '$match': {
                    '$or': [
                        {'sender_id': current_user_id},
                        {'recipient_id': current_user_id}
                    ]
                }
            },
            {
                '$sort': {'created_at': -1}
            },
            {
                '$group': {
                    '_id': {
                        '$cond': [
                            {'$eq': ['$sender_id', current_user_id]},
                            '$recipient_id',
                            '$sender_id'
                        ]
                    },
                    'last_message': {'$first': '$$ROOT'},
                    'unread_count': {
                        '$sum': {
                            '$cond': [
                                {
                                    '$and': [
                                        {'$eq': ['$recipient_id', current_user_id]},
                                        {'$eq': ['$read', False]}
                                    ]
                                },
                                1,
                                0
                            ]
                        }
                    }
                }
            },
            {
                '$sort': {'last_message.created_at': -1}
            }
        ]
        
        conversations = list(db.messages.aggregate(pipeline))
        
        # Enhance with user info
        formatted_conversations = []
        for conv in conversations:
            other_user_id = conv['_id']
            other_user = db.users.find_one({'_id': other_user_id})
            last_msg = conv['last_message']
            
            formatted_conversations.append({
                'user_id': str(other_user_id),
                'user_name': other_user.get('fullName', 'Unknown') if other_user else 'Unknown',
                'user_role': other_user.get('role') if other_user else 'unknown',
                'last_message': {
                    'message': last_msg.get('message', ''),
                    'sender_id': str(last_msg.get('sender_id')),
                    'sender_name': last_msg.get('sender_name', 'Unknown'),
                    'created_at': last_msg.get('created_at').isoformat() if last_msg.get('created_at') else None
                },
                'unread_count': conv['unread_count'],
                'booking_id': str(last_msg.get('booking_id')) if last_msg.get('booking_id') else None
            })
        
        return jsonify({
            'total_conversations': len(formatted_conversations),
            'conversations': formatted_conversations
        }), 200
        
    except Exception as e:
        print(f"Error fetching conversations: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Failed to fetch conversations: {str(e)}'}), 500

@messaging_bp.route('/unread-count', methods=['GET'])
@token_required
def get_unread_count():
    """Get count of unread messages for current user"""
    try:
        db = get_database()
        current_user_id = ObjectId(request.current_user['user_id'])
        
        unread_count = db.messages.count_documents({
            'recipient_id': current_user_id,
            'read': False
        })
        
        return jsonify({
            'unread_count': unread_count
        }), 200
        
    except Exception as e:
        print(f"Error fetching unread count: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Failed to fetch unread count: {str(e)}'}), 500

@messaging_bp.route('/mark-read', methods=['POST'])
@token_required
def mark_messages_read():
    """Mark messages as read"""
    try:
        db = get_database()
        data = request.get_json() or {}
        current_user_id = ObjectId(request.current_user['user_id'])
        
        other_user_id = data.get('other_user_id')
        message_ids = data.get('message_ids', [])
        
        # Build query
        query = {
            'recipient_id': current_user_id,
            'read': False
        }
        
        # Filter by other user if provided
        if other_user_id:
            try:
                other_user_obj_id = ObjectId(other_user_id)
                query['sender_id'] = other_user_obj_id
            except:
                return jsonify({'error': 'Invalid other_user_id'}), 400
        
        # Filter by specific message IDs if provided
        if message_ids:
            try:
                message_obj_ids = [ObjectId(msg_id) for msg_id in message_ids]
                query['_id'] = {'$in': message_obj_ids}
            except:
                return jsonify({'error': 'Invalid message_ids'}), 400
        
        # Mark as read
        result = db.messages.update_many(
            query,
            {'$set': {'read': True, 'read_at': datetime.utcnow()}}
        )
        
        return jsonify({
            'message': 'Messages marked as read',
            'updated_count': result.modified_count
        }), 200
        
    except Exception as e:
        print(f"Error marking messages as read: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Failed to mark messages as read: {str(e)}'}), 500
