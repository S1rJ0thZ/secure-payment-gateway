CREATE DATABASE IF NOT EXISTS veloragate;
CREATE DATABASE IF NOT EXISTS card_network;

CREATE DATABASE IF NOT EXISTS simulated_bank_a;
CREATE DATABASE IF NOT EXISTS simulated_bank_b;
CREATE DATABASE IF NOT EXISTS simulated_bank_c;

-- Create procedure to loop and create multiple bank databases (Incomplete)
CREATE PROCEDURE CreateSimulatedBankDBs(IN prefix VARCHAR(50), IN end_letter CHAR(1))