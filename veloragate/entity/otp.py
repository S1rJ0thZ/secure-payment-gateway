# otp model
#
# File name: otp.py

from sqlalchemy.dialects.mysql import INTEGER
from datetime import datetime, timezone, timedelta

from database import db


class OTP(db.Model):
    """Entity mapped to the existing veloragate.otp table."""

    __tablename__ = "otp"   # Real name of the database


    # db.Column(name(optional), type, primary_key, nullable=True, unique, default, server_default(SQL expression), index(bool), ForeignKey)
    otp_id = db.Column(
        INTEGER(unsigned=True), 
        primary_key=True, 
        autoincrement=True
        )

    # db.ForeignKey('table_name.column_name')
    user_id = db.Column(
        INTEGER(unsigned=True), 
        db.ForeignKey("users.user_id"), 
        nullable=False
        )

    tx_ref = db.Column(
        db.String(255),
        # Temporarily not a ForeignKey because the transactions table has not
        # been implemented yet. Restore db.ForeignKey("transactions.tx_ref")
        # when that table and its SQLAlchemy entity exist.
        db.ForeignKey("transactions.transaction_ref"),
        nullable=True,
        )

    otp_hash = db.Column(
        db.String(255), 
        nullable=False
        )


    expiry_time = db.Column(
        db.DateTime(), 
        nullable=False,
        default= lambda: datetime.now(timezone.utc) + timedelta(minutes=2)  # lambda (anonymous func) recalculates the system time (don't just store the bootup time)
        
        # 2nd method: 
        # server_default = text("CURRENT_TIMESTAMP + INTERVAL 2 MINUTE")     # Calculate time in database
        )
    
    '''
        server_default = db.func.current_timestamp()      # Uses AIVEN's clock NOT our device
            * Uses MYSQL's system clock

        TIMESTAMP (Ensures expiration checks stay consistent)
            * Converts and stores values to UTC under the hood
            * Converts to active session's timezone on retreival
        
        DATETIME
            * Stores literal wall-clock time (No timezone conversion)
    '''

    attempts_count = db.Column(
        db.Integer,
        nullable=False,
        default=3
    )
    
    is_active = db.Column(
        db.Boolean, 
        default=True,
        nullable=False
    )
