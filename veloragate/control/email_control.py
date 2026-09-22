# Used by system to send emails to users
#
# Use case:
#   * Send otp to user (Registration verification, High-risk transaction approval)
#
# File: email_control.py

import os
from pathlib import Path

from dotenv import load_dotenv
import logging
import random
import time

import smtplib
import ssl
from email.message import EmailMessage


# Always load VeloraGate's own configuration after the monorepo reorganisation.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")


# Configure logger
logger = logging.getLogger(__name__)


# Email user the OTP
def send_otp_email(recipient_email:str, otp_code:str) -> bool:
    # Define variables
    subject = 'OTP Verification'
    sender_email = os.getenv("SENDER_EMAIL")
    sender_password = os.getenv("SENDER_PASSWORD")
    smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")    # 2nd arg: Default value (in case reading from .env fails)
    smtp_port = int(os.getenv("SMTP_PORT", 587))

    if not (sender_email and sender_password):      # Log error if either email or password dont have
        logger.error("Missing SENDER_EMAIL / SENDER_PASSWORD environment variables")
        return False


    # Construct email message
    msg = EmailMessage()        # Initialize email message container

    # Define message header
    msg['Subject'] = subject
    msg['From'] = sender_email
    msg['To'] = recipient_email

    # Set plaintext body (main content fallback)
    msg.set_content(f"Your verification code is: {otp_code}. It expires in 3 minutes.")


    # Old version
    '''
                <!-- Header with Velora Gate name -->
                <div style="display: flex; align-items: center; margin-bottom: 24px;">
                    <div style="background-color: #4f6ef7; width: 36px; height: 36px; border-radius: 8px; display: flex; align-items: center; justify-content: center; font-weight: bold; color: #ffffff; margin-right: 12px; font-size: 18px;">
                        V
                    </div>
                    <span style="font-size: 20px; font-weight: 700; color: #f7f9fc; letter-spacing: -0.5px;">VeloraGate</span>
                </div>
    '''

    # Set HTML alternative
    html_message = html_body = f"""
    <html>
        <body style="font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background-color: #06080d; color: #f7f9fc; margin: 0; padding: 40px 10px;">
            <div style="max-width: 440px; margin: 0 auto; background-color: #0c1525; border: 1px solid rgba(151, 174, 214, 0.15); border-radius: 12px; padding: 32px; box-shadow: 0 30px 80px rgba(0, 0, 0, 0.28);">
          
            <!-- Header with Brand Name (Email-Safe Centering) -->
            <table border="0" cellpadding="0" cellspacing="0" style="margin-bottom: 24px;">
                <tr>
                    <td valign="middle" style="padding-right: 12px;">
                        <!-- V Badge Container -->
                        <table border="0" cellpadding="0" cellspacing="0" width="36" height="36" style="background-color: #4f6ef7; border-radius: 8px;">
                            <tr>
                                <td align="center" valign="middle" style="font-family: Arial, sans-serif; font-size: 18px; font-weight: bold; color: #ffffff; line-height: 36px; height: 36px; text-align: center;">
                                    V
                                </td>
                            </tr>
                        </table>
                    </td>

                    <td valign="middle" style="font-family: Arial, sans-serif; font-size: 20px; font-weight: 700; color: #f7f9fc; letter-spacing: -0.5px;">
                        VeloraGate
                    </td>
                </tr>
            </table>

            
            <h2 style="color: #f7f9fc; font-size: 20px; margin-top: 0; margin-bottom: 8px;">Verification Required</h2>
            <p style="color: #94a3b8; font-size: 14px; margin-bottom: 24px; line-height: 1.5;">
                Use the secure code below to complete your authentication request:
            </p>
          
            
            <!-- OTP Container matched to --blue (#4f6ef7) -->
            <div style="background-color: #4f6ef7; color: #ffffff; padding: 16px; font-size: 28px; font-weight: 700; letter-spacing: 6px; text-align: center; border-radius: 8px; margin-bottom: 24px;">
                {otp_code}
            </div>
          
            
            <p style="font-size: 12px; color: #66758d; margin: 0; border-top: 1px solid rgba(151, 174, 214, 0.15); padding-top: 16px;">
                This verification code expires in 3 minutes. If you did not request this, please ignore this email.
            </p>

            </div>
        </body>
    </html>
    """

    msg.add_alternative(html_message, subtype='html')   # Attach html version

    # Send email
    result = send_email(msg=msg, smtp_server=smtp_server, smtp_port=smtp_port, 
               sender_email=sender_email, sender_password=sender_password, recipient_email=recipient_email)

    return result



# Send email using SMTP with TLS enabled and retry mechanism
def send_email(msg, smtp_server, smtp_port, sender_email, sender_password, recipient_email, max_retries=3) -> bool:
    context = ssl.create_default_context()

    # Define error types
    fatal_errors = (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused)
    retryable_errors = (ssl.SSLError, smtplib.SMTPException, OSError)

    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"Email attempt {attempt} of {max_retries}...")

            with smtplib.SMTP(smtp_server, smtp_port, timeout=10) as server:
                server.starttls(context=context)   # Upgrade connection to TLS
                server.login(sender_email, sender_password)     # Login to gmail
                server.send_message(msg)

                logger.info(f"OTP successful dispatched to {recipient_email}")
                return True

        except fatal_errors as e:
            # Stop sending immediately
            logger.error(f"Fatal error: {e}. Authentication failed. Stopped retry loop")
            break

        except retryable_errors as e:
            logger.warning(f"Attempt {attempt} failed due to temporary issue: {e}")

            if attempt == 3:
                logger.exception("Max retries reached. Email delivery failed")

            # Apply exponential increase to the retry wait time + Jitter
            sleep_time = (2 ** attempt) + random.uniform(0, 1)
            logger.info(f"Retrying in {sleep_time:.2f} seconds...")
            time.sleep(sleep_time)      # Flask is synchronous so must use time.sleep()

        except Exception as generic_err:
            logger.error(generic_err)

    return False
