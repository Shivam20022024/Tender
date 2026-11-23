
from crawler.client import GailClient

client = GailClient()

try:
    response = client.get_homepage()

    print("Connection successful!")
    print("Status Code:", response.status_code)
    print("Final URL:", response.url)
    print("Page Size:", len(response.content), "bytes")

finally:
    client.close()
