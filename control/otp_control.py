# OTP control module
#
# Functions:
#   * generate_otp_code()
#   * hash_otp()
#   * create_and_store_otp()
#
# Ideas:
#   * For validate_otp() add a status (type: enum)  --> Explain the type of failure + Allow boundary to decide what action to take (eg. lock the account, write to audit logs etc.)
#
# File name: otp.py


import sys
import logging

import secrets
import bcrypt   
import string
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update, and_, or_
from sqlalchemy import exc

from control.email_control import send_otp_email


# sys.path.append(os.path.abspath(os.path))

from database import db
from entity.otp import OTP
from entity.user import User

'''
Add to requirements.txt
* bcrypt
'''


# Set up logging to output to stderr
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s]\tModule:%(name)s\n%(message)s",
    stream=sys.stderr
)

logger = logging.getLogger(__name__)


# Generate crypto secure random 6 digit otp
def generate_otp_code(length:int=6) -> str:
    # Use python secrets module to generate OTP
    #   secret.choice(SetOfChars)  --> Choose a single crypto secure random char from a set
    #   "".join(lst)    --> Join elements in list into a string with separator ""
    otp = "".join((secrets.choice(string.digits) for _ in range(length)))

    # Return raw otp
    return otp
    

# Get otp hash value
def hash_otp(otp: str) -> str:
    # bcrypt.gensalt()  ->  Generates a random salt (Returns bytes object)
    salt = bcrypt.gensalt()

    # bcrypt.hashpw(secret, salt)    ->  Hash a secret/password
    #   * secret (bytes object)
    #   * salt (bytes object)
    #
    # Returns: algo + costFactor + salt + hash (bytes object)
    #
    # Encode otp string to bytes object
    hashed_otp = bcrypt.hashpw(otp.encode('utf-8'), salt).decode('utf-8')

    return hashed_otp




# Workflow: Generate OTP for a user, store the OTP in db and Send the OTP email to the user
def create_otp(user_id:int, tx_ref:str=None) -> bool:
    # Initialize variables
    otp_length = 6
    valid_minutes = 3

    # Generate new otp
    otp = generate_otp_code(otp_length)
    # Hash otp
    otp_hash = hash_otp(otp)

    # Get expiry time (3 mins)
    expiry_time = datetime.now(timezone.utc) + timedelta(minutes=valid_minutes)
    expiry_time = expiry_time.isoformat()


    # Invalidate user's previous otps
    #   * Check for the user's previous active otps and update 'is_active' to False
    # 
    # db.session.scalar(query)  --> Returns a list of models
    deactivate_old_otps = update(OTP).where(
                                        OTP.user_id == user_id, 
                                        OTP.is_active == True
                                ).values(is_active=False)

    try:
        # Execute UPDATE statement
        deactivation_result = db.session.execute(deactivate_old_otps)

    except exc.SQLAlchemyError as e:
        db.session.rollback()   # Prevent data poisoning
        logger.error(f"Database execution failed: {e}")
        return False


    # Create and insert new OTP record in otp table 
    # 
    # Parameters: otp_id, user_id, tx_ref, otp_hash, expiry_time, attempts_count, is_active
    try:
        new_otp = OTP(user_id=user_id, tx_ref=tx_ref, otp_hash=otp_hash, expiry_time=expiry_time)
        insert_record = db.session.add(new_otp)     # Place OTP object into session's internal tracker

        # Execute INSERT statement
        db.session.commit()

    except exc.SQLAlchemyError as e:
        db.session.rollback()   # Prevent data poisoning
        logger.error(f"Database commit failed: {e}")
        return False


    # Send otp to user
    try:
        get_user_email = select(User.email).where(User.user_id == user_id)
        user_email = db.session.execute(get_user_email).scalar_one_or_none()

    except exc.SQLAlchemyError as e:
        logger.error(f"Database execution failed: {e}")
        return False

    if not user_email:
        logger.error(f"No email record")
        return False

    email_sent = send_otp_email(user_email, otp)    # Send otp email to the user's email


    return True, 'OTP successfully created'    # All operations successful




# Validate user input against active database
def validate_otp(user_id:int, user_input:str) -> bool:
    # Intialize variables
    current_time = datetime.now(timezone.utc)

    # Search db and retrieve the active otp row based on current user_id
    get_otp_record = select(OTP).where(
                        OTP.user_id == user_id,
                        OTP.is_active == True
                    )
    
    try:
        # Execute the SELECT statement
        #   db.session.scalars(statement)   --> Returns an iterable
        #   one_or_none()   --> Returns either 1 record or return None (Only one active OTP per user at any one time)
        record = db.session.scalars(get_otp_record).one_or_none()

        # We can do more robust error handling later`
        '''
        except exc.DBAPIError as e:
            db.session.rollback()
            record = None
            print()
        '''

    except exc.SQLAlchemyError as e:
        db.session.rollback()   # Prevents database session from locking
        record = None
        logger.error(f"Database execution failed: {e}")


    # Check if OTP record exists
    if record is None:
        print("No valid OTP record found")
        return False


    # Run Validation Checks for OTP

    # Check attempt_count and otp expiry before validation step
    if current_time > record.expiry_time or record.attempts_count <= 0:

        # DONT do loops to retry the commit, Need to fix the issue first or the commit wont work (DANGENROUS)
        '''
        # Keep trying to deactivate otp until it works
        successful = False

        while not successful:    
        ''' 
        try:
            # Deactivate OTP
            record.is_active = False
            db.session.commit()

        except exc.SQLAlchemyError as e:
            db.session.rollback()
            logger.error(f"Database update failed: {e}")
        '''
        else:
            successful = True   # Set deactivation status to success
        '''

        # Return false since attempt count exceeded
        return False


    # Validate OTP hash
    #   bcrypt.checkpw(input, otp_hash)   --> Concat user_input with salt, hash and compare ( hash(user_input + salt) )
    #       Parameters: 
    #           * input     (bytes)
    #           * otp_hash  (bytes)
    valid = bcrypt.checkpw(user_input.encode('utf-8'), record.otp_hash.encode('utf-8'))

    if not valid:
        try:
            # Decrement attempt_counts if otp is wrong
            record.attempts_count = max(record.attempts_count - 1, 0)      # Can set directly as object instance is attached to session's 'Identity map' (Changes get tracked by session)

            # Check attempts_count again
            if record.attempts_count <= 0:
                # Deactivate OTP
                record.is_active = False

            db.session.commit()     # Commit all changes to db
    
        except exc.SQLAlchemyError as e:
            db.session.rollback()
            logger.error(f"Database update failed: {e}")

        # Return false since user enter invalid otp
        return False

    else:
        # Validated OTP is deactivated as well
        try:
            record.is_active = False
            db.session.commit()

        except exc.SQLAlchemyError as e:
            db.session.rollback()
            logger.error(f"Database update failed: {e}")

        # If all checks pass, return true
        return True




# Call only for testing
def main():
    '''
    # Test generate_otp
    otp = generate_otp_code(6)

    print(otp)  
    

    return
    '''
    # Cannot run tests here cuz initialization order is:
    #   1) app
    #   2) db
    #   3) everything else
    #
    # No db means cant test




if __name__ == "__main__":
    main()