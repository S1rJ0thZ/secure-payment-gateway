# Test module
#
# File name: otp+email_test_module.py


import sys
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent

sys.path.append(str(root_dir))

from app import create_app
import random
import string

from control.otp_control import generate_otp_code, hash_otp, create_otp, validate_otp
from control.email_control import send_otp_email

app = create_app()


# Helper functions
def show_result(module_name:str, result:bool):
    message = "FAILED"
    if result:
        message = "SUCCESS"

    print(f"'{module_name}'\tTest result: {message}\n")


# otp_control.py test
def test_otp_control():
    try: 
        user_id = int('1772619')
        wrong_otp = ''.join(random.choices(string.digits, k=6))

        # Test generate_otp_code
        otp = generate_otp_code(6)
        print(f"Generated OTP: {otp}\n")


        # Test hash_otp
        otp_hash = hash_otp(otp)
        print(f"Hashed OTP: {otp_hash}\n")
        
        # Test create_and_store_otp()
        result, status = create_otp(user_id)
        print(f"Create OTP and update table: {status}\n")


        # Test validate otp
        # Wrong otp
        answer = validate_otp(user_id, wrong_otp)
        print(f"Result is {answer}")

        # Correct
        answer = validate_otp(user_id, otp)
        print(f"Result is {answer}")

    
    except Exception as e:
            print(f"Test failed: {e}\n")
            return False

    return True


# email_control.py test
def test_email_control():
    recipient = 'jotham.wong@gmail.com'
    otp = generate_otp_code(6)

    result = send_otp_email(recipient, otp)

    return result




def main():
    # Wrapping in app_context keeps Flask & SQLAlchemy happy
    with app.app_context():
        # Run otp control test
        
        result = test_otp_control()

        show_result("otp_control.py", result)
        

        '''
        # Run email_control test
        result = test_email_control()
        show_result("email_control.py", result)
        '''



if __name__ == '__main__':
    main()