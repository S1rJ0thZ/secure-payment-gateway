# Payment Control
#
# File name: payment_control.py


from abc import ABC, abstractmethod

from database import db


# Abstract base class of all payment methods
class Payment(ABC):
    # Validates the payment request
    @abstractmethod
    def validate_payload(self, request_data):
        pass


    # Process the payment
    @abstractmethod
    def process_payment(self, payload):
        pass




class CardPayment(Payment):
    def validate_payload(self, data: dict) -> bool:
        return


    def process_payment(self, payload) -> bool:
        # 
        return


    # Handle credential storage in HSM / Secure vault
    #   Returns: Token for merchant to use
    def tokenise_credentials():

        return 




# Payment orchectrator
def execute_payment():