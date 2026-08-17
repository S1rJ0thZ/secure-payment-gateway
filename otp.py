# Generate secure crypto-random otp to be stored in db
#
# File name: otp.py

from flask import Flask
from database import db, OTP
import secrets
from flask_bcrypt import Bcrypt
import string
from datetime import datetime, timedelta, timezone


class OTP():
    def __init__(self, app:Flask):
        self.bcrypt = Bcrypt(app)


    # Generate OTP for a user, store the OTP in db and Send the OTP email to the user
    def generate(self, user_id, tx_ref=None) -> None:
        # Use python secrets module to generate OTP
        #   secret.choice(SetOfChars)  --> Choose a single crypto secure random char from a set
        #   "".join(lst)    --> Join elements in list into a string with separator ""
        otp = "".join((secrets.choice(string.digits) for _ in range(6)))

        # Send OTP to user


        # Use Bcrypt to hash the OTP
        #   bcrypt.generate_password_hash(password) --> Hash password and return bytes object
        otp_hash = self.bcrypt.generate_password_hash(otp).decode('utf-8')

        # Get expiry time (3 mins)
        current_time = datetime.now(timezone.utc)
        expiry_time = current_time + timedelta(minutes=3)
        expiry_time = expiry_time.isoformat()

        # Create OTP record in OTPs table (Generate otp_id, user_id, tx_ref, otp_hash, expiry_time=timestamp, attempts_count=3, is_active=True)
        new_otp = OTPs(user_id=user_id, tx_ref=tx_ref, otp_hash=otp_hash, expiry_time=expiry_time, attempts_count=3, is_active=True)
        db.session.add(new_otp)

    
    def validate(self, user_id, user_input) -> bool:
        # Retrieve the row based on current user_id
        OtpData = 
        otp_hash = otpData.
        expiry_time = otpData.
        attempt_count = otpData.
        
        # Check if attempt count exceeded count or otp has expired
        if attempt_count >= 3 or 
            # Compare OTPs
            valid = self.bcrypt.check_password_hash(otp_hash, user_input)

            if not valid:
                # Reduce attempt count
                attempt_count -= 1
                OtpData.attempt_count = attempt_count

            



        return


