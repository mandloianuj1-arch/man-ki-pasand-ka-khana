
import hashlib
import secrets
import getpass

password = getpass.getpass("Enter new admin password: ")
salt = secrets.token_hex(16)
iterations = 260000

hashed = hashlib.pbkdf2_hmac(
    "sha256",
    password.encode(),
    salt.encode(),
    iterations
).hex()

print("\nYour password hash:")
print(f"pbkdf2_sha256${iterations}${salt}${hashed}")
