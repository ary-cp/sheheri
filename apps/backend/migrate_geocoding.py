import sys
import os
import time
import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

# Add the app directory to sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal
from app.models import Post

NOMINATIM = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "Sheheri-Migration/1.0 (contact@sheheri.app)"

def geocode_place(place_name: str):
    print(f"Geocoding: {place_name}...")
    try:
        params = {
            "q": place_name,
            "format": "json",
            "limit": 1
        }
        headers = {"User-Agent": USER_AGENT}
        with httpx.Client() as client:
            response = client.get(NOMINATIM, params=params, headers=headers)
            if response.status_code == 200:
                data = response.json()
                if data:
                    return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception as e:
        print(f"Error geocoding {place_name}: {e}")
    return None, None

def run_migration():
    session = SessionLocal()
    try:
        # Get unique places that lack coordinates
        stmt = select(Post.place).where(
            (Post.latitude == None) | (Post.longitude == None)
        ).distinct()
        places = session.scalars(stmt).all()
        
        print(f"Found {len(places)} unique places to geocode.")
        
        for place in places:
            lat, lon = geocode_place(place)
            if lat and lon:
                print(f"Updating {place} with {lat}, {lon}")
                session.execute(
                    update(Post)
                    .where(Post.place == place)
                    .where((Post.latitude == None) | (Post.longitude == None))
                    .values(latitude=lat, longitude=lon)
                )
                session.commit()
            
            # Respect Nominatim rate limit (1 request per second)
            time.sleep(1.2)
            
    finally:
        session.close()

if __name__ == "__main__":
    run_migration()
