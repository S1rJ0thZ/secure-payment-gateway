# Payment API
#
# File name: payment_boundary.py

import os
import logging
from datetime import datetime
from functools import wraps     # Ensures the function being wrapped has its __name__ and __doc__ attriutes preserved
from dotenv import load_dotenv 

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
    )

import jwt

from boundary.login_boundary import begin_email_verification, role_required

from database import db
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from entity.merchant_api_key import MerchantAPIKey
from entity.merchant import Merchant


'''
Include in requirements.txt:
    * jwt
'''


logger = logging.getLogger(__name__)    


# Initialize payments blueprint
payment_blueprint = Blueprint('payment', __name__)




# API security
#   Input: 
def validate_API_credentials(client_id, api_secret) -> bool:
    # Retrieve api key record
    find_key_record = select(MerchantAPIKey).where(
        MerchantAPIKey.client_id == client_id
    )

    try:
        key_record = db.session.scalars(find_key_record)

    except SQLAlchemyError as e:
        db.session.rollback()
        logger.exception("Failed to read database")
        key_record = False

    # Check if record exists
    if not key_record:
        logger.exception("client_id not found")
        return False
    else:







# Create create initial pending transaction record
@payment_blueprint.route("/api/v1/payment-intents", methods='POST')
def payment_intent():
    # Validate merchant's api key


    # Find merchant from the merchant's table
    merchant_id = session['user_id']

    # Check if the merchant_id exists in merchants table
    merchant = db.session.get(Merchant, merchant_id)

    # Retreive payment details from the form


# Display checkout page
@payment_blueprint.route("/checkout/<payment_reference>")
def checkout():
    return render_template('checkout.html')


# Route to tokenize customer card details from i-frame
@payment_blueprint.route("/api/v1/tokens", methods='POST')
def get_token():
    return


# Handling merchant charge (Payment orchestrator)
@payment_blueprint.route("/api/v1/payment-intents/<payment_reference>/confirm", methods=['POST'])
def confirm_payment_intent(payment_reference):
    # Validate API access token (JWT)
    #   session token and CSRF token (Authenticate user)
    #   * Accounts for CSRF attacks
    #   * Does not prevent XSS


    # Validate merchant API key in HTTP header


    # Define variables
    data = request.get_json()
    payment_method_code = data.get('payment_method')
    payment_payload = data.get("payload")

    # Check payment type

    # Validate credentials (Called from payment_control.py)

    # Execute payment
    

    return


