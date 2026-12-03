#Reads the JSON data
import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent

COMPANY_DOCS_DIR = DATA_DIR/ "company_docs"

def get_products():
    with open(DATA_DIR / "products.json", encoding="utf-8") as file:
        return json.load(file)

