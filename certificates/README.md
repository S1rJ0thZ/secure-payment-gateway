# Local TLS certificates

The project uses one local development certificate authority (CA) to sign a
different TLS certificate for every service. Generate the local PKI from the
repository root:

```powershell
.\.venv\Scripts\python.exe ".\tools (internal)\generate_local_tls.py"
```

Generated certificates and private keys are stored under
`certificates/local/`. That directory is ignored by Git. Do not commit or share
any `.key` file, especially `fyp-root-ca.key`.

## Local hostnames

Open `C:\Windows\System32\drivers\etc\hosts` as an administrator and add:

```text
127.0.0.1 veloragate.test
127.0.0.1 merchant.test
127.0.0.1 card-network.test
127.0.0.1 bank-a.test
127.0.0.1 bank-b.test
127.0.0.1 bank-c.test
```

The hosts file only resolves names to the local computer. It does not enable
TLS or choose a port. Each service still needs to be configured to load its own
certificate and private key.

The Flask entry points use TLS on their existing ports:

```text
https://veloragate.test:5000
https://merchant.test:8000
https://card-network.test:5004
https://bank-a.test:5001
https://bank-b.test:5002
https://bank-c.test:5003
```

The browser-facing services can be opened at the first two URLs. The remaining
URLs are service APIs. Inter-service clients must use these HTTPS hostnames and
verify them with `fyp-root-ca.crt`; do not use `verify=False`.

## Trust model

Install only the public root certificate
`certificates/local/ca/fyp-root-ca.crt` into the local machine's trusted root
store. Never install, distribute, or expose `fyp-root-ca.key`.

Python HTTP clients must also be configured to verify servers against
`fyp-root-ca.crt`. Do not disable verification with `verify=False`.

These certificates are for local development and FYP demonstrations only, not
for an Internet-facing deployment.
