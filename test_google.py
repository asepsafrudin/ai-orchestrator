import json
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

with open("/home/aseps/config/credentials/google/token_contacts.json", "r") as f:
    creds = Credentials.from_authorized_user_info(json.load(f))
    
service = build('people', 'v1', credentials=creds)
results = service.people().connections().list(
    resourceName='people/me',
    pageSize=1000,
    personFields='names,phoneNumbers,memberships'
).execute()

connections = results.get('connections', [])
print(f"Total connections fetched: {len(connections)}")
for person in connections:
    names = person.get('names', [])
    if names:
        name = names[0].get('displayName', '').lower()
        if 'ghs' in name:
            print(f"Found GHS in name: {name}")
            phones = person.get('phoneNumbers', [])
            print(f"Phones: {phones}")
