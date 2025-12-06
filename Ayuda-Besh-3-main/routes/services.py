# routes/services.py

from flask import Blueprint, request, jsonify
from lib.mongodb import get_database
from lib.decorators import token_required
from datetime import datetime
from bson.objectid import ObjectId

services_bp = Blueprint('services', __name__)

@services_bp.route('/services', methods=['GET'])
def get_services():
    """Get all available service categories"""
    db = get_database()
    services = list(db.services.find({}, {'_id': 0}))
    if not services:
        # Initialize default services if empty
        default_services = [
            {"name": "Domestic Cleaning", "category": "cleaning", "description": "Home cleaning services"},
            {"name": "Plumbing", "category": "plumbing", "description": "Pipe and fixture repairs"},
            {"name": "Electrical Work", "category": "electrical", "description": "Wiring and electrical installations"},
            {"name": "Pest Control", "category": "pest_control", "description": "Insect and rodent removal"},
            {"name": "Appliance Installation", "category": "appliance", "description": "Installation of household appliances"},
            {"name": "General Maintenance", "category": "maintenance", "description": "General home repair services"},
            {"name": "Online Services", "category": "online_services", "description": "Remote and digital services"}
        ]
        db.services.insert_many(default_services)
        services = default_services
    return jsonify(services), 200

@services_bp.route('/providers', methods=['GET'])
def get_providers():
    """Get available providers with filtering"""
    db = get_database()
    service_type = request.args.get('service')
    location = request.args.get('location')
    
    query = {'role': 'provider', 'is_verified': True}
    if service_type:
        query['services_offered'] = {'$in': [service_type]}
    if location:
        query['location'] = location
    
    providers = list(db.users.find(query, {
        'password': 0,
        'is_verified': 0
    }))
    
    # Convert ObjectId to string
    for provider in providers:
        provider['_id'] = str(provider['_id'])
    
    return jsonify(providers), 200

@services_bp.route('/book', methods=['POST'])
@token_required
def book_service():
    """Customer books a service"""
    data = request.get_json()
    if not data or not all(k in data for k in ('provider_id', 'service_type', 'booking_time', 'price')):
        return jsonify({'error': 'Missing required fields'}), 400
    
    db = get_database()
    booking = {
        'customer_id': ObjectId(data['customer_id']),
        'customer_name': data.get('customer_name', ''),
        'customer_email': data.get('customer_email', ''),
        'customer_phone': data.get('customer_phone', ''),
        'provider_id': ObjectId(data['provider_id']),
        'service_type': data['service_type'],
        'booking_time': datetime.fromisoformat(data['booking_time']),
        'service_address': data.get('service_address', ''),
        'special_instructions': data.get('special_instructions', ''),
        'status': 'pending',
        'price': data.get('price', 0),
        'final_price': None,  # Will be set by provider
        'created_at': datetime.utcnow()
    }
    
    result = db.bookings.insert_one(booking)
    return jsonify({'booking_id': str(result.inserted_id), 'message': 'Booking created successfully'}), 201

@services_bp.route('/update-profile', methods=['GET', 'POST'])
@token_required
def update_provider_profile():
    """Get or update provider's service profile"""
    if request.method == 'GET':
        # Return current user profile
        db = get_database()
        user = db.users.find_one(
            {'_id': ObjectId(request.current_user['user_id'])},
            {'password': 0}
        )
        if user:
            user['_id'] = str(user['_id'])
        return jsonify({'user': user}), 200
    
    # POST method - update profile
    """Update provider's service profile"""
    if request.current_user.get('role') != 'provider':
        return jsonify({'error': 'Only providers can update profile'}), 403
    
    data = request.get_json()
    db = get_database()
    
    # Build update data - include all fields that might be updated
    update_data = {}
    
    # Service-related fields
    if 'services' in data:
        update_data['services_offered'] = data.get('services', [])
    if 'hourly_rate' in data:
        update_data['hourly_rate'] = data.get('hourly_rate', 500)
    if 'location' in data:
        update_data['location'] = data.get('location', '')
    if 'description' in data:
        update_data['description'] = data.get('description', '')
    if 'service_radius' in data:
        update_data['service_radius'] = data.get('service_radius', 0)
    if 'equipment' in data:
        update_data['equipment'] = data.get('equipment', '')
    
    # Personal information fields
    if 'fullName' in data:
        update_data['fullName'] = data.get('fullName', '')
    if 'email' in data:
        # Check if email is already in use by another user
        existing_user = db.users.find_one({
            'email': data.get('email'),
            '_id': {'$ne': ObjectId(request.current_user['user_id'])}
        })
        if existing_user:
            return jsonify({'error': 'Email already in use'}), 400
        update_data['email'] = data.get('email', '')
    
    if not update_data:
        return jsonify({'error': 'No fields to update'}), 400
    
    result = db.users.update_one(
        {'_id': ObjectId(request.current_user['user_id'])},
        {'$set': update_data}
    )
    
    if result.modified_count > 0 or result.matched_count > 0:
        # Return updated user data
        updated_user = db.users.find_one(
            {'_id': ObjectId(request.current_user['user_id'])},
            {'password': 0}
        )
        if updated_user:
            updated_user['_id'] = str(updated_user['_id'])
        return jsonify({
            'message': 'Profile updated successfully',
            'user': updated_user
        }), 200
    return jsonify({'error': 'Failed to update profile'}), 500

@services_bp.route('/available-services', methods=['GET'])
def get_available_services():
    """Get all services from verified providers for customer dashboard"""
    db = get_database()
    
    # Get all verified providers
    providers = list(db.users.find(
        {'role': 'provider', 'is_verified': True},
        {'password': 0}
    ))
    
    # Get service categories for descriptions
    service_categories = {}
    for service in db.services.find({}):
        service_categories[service.get('category', '')] = {
            'name': service.get('name', ''),
            'description': service.get('description', '')
        }
    
    # Build list of available services (one entry per provider-service combination)
    available_services = []
    for provider in providers:
        provider_id = str(provider['_id'])
        services_offered = provider.get('services_offered', [])
        location = provider.get('location', 'Not specified')
        description = provider.get('description', '')
        hourly_rate = provider.get('hourly_rate', 500)
        company_name = provider.get('username', 'Unknown Company')  # Company name (username)
        owner_name = provider.get('fullName', 'Unknown Owner')  # Owner's full name
        rating = provider.get('rating', 0)
        
        # If provider has services_offered, create entry for each service
        if services_offered and len(services_offered) > 0:
            for service_type in services_offered:
                service_info = service_categories.get(service_type, {})
                service_name = service_info.get('name', service_type.replace('_', ' ').title())
                service_description = service_info.get('description', description or 'Professional service provider')
                
                available_services.append({
                    'provider_id': provider_id,
                    'company_name': company_name,
                    'owner_name': owner_name,
                    'service_type': service_type,
                    'service_name': service_name,
                    'description': description or service_description,
                    'location': location,
                    'hourly_rate': hourly_rate,
                    'rating': rating
                })
        else:
            # If provider has no services specified, show them as "General Services"
            available_services.append({
                'provider_id': provider_id,
                'company_name': company_name,
                'owner_name': owner_name,
                'service_type': 'general',
                'service_name': 'General Services',
                'description': description or 'Professional service provider',
                'location': location,
                'hourly_rate': hourly_rate,
                'rating': rating
            })
    
    return jsonify(available_services), 200