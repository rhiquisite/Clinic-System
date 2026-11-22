import sys, getpass
from dotenv import load_dotenv
load_dotenv()
from backend.users import create_user
username = input("Admin username: ")
create_user(username, getpass.getpass("Password (8+ chars): "), input("Full name: "), "admin")
print("Admin created.")
