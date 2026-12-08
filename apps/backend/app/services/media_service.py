import os
import anyio
import cloudinary
import cloudinary.uploader
from typing import Optional
from ..config import get_settings

class MediaService:
    def __init__(self):
        settings = get_settings()
        self.cloud_name = settings.cloudinary_cloud_name
        self.api_key = settings.cloudinary_api_key
        self.api_secret = settings.cloudinary_api_secret
        self.folder = settings.cloudinary_folder

        if all([self.cloud_name, self.api_key, self.api_secret]):
            cloudinary.config(
                cloud_name=self.cloud_name,
                api_key=self.api_key,
                api_secret=self.api_secret,
                secure=True
            )
            self.configured = True
        else:
            self.configured = False

    async def upload_file(self, file_data: bytes, filename: str) -> Optional[str]:
        """
        Uploads bytes to Cloudinary and returns the secure public URL.
        """
        if not self.configured:
            print("MediaService: Cloudinary NOT configured in Settings. Falling back.")
            return None

        try:
            print(f"MediaService: Attempting Cloudinary upload for {filename}...")
            # Cloudinary uploader takes file bytes directly. It is a blocking
            # network call: run on a few threads of its own, or the upload would
            # pause every other request of this process until Cloudinary answered.
            from ..database import private_limiter
            upload_result = await anyio.to_thread.run_sync(
                lambda: cloudinary.uploader.upload(
                    file_data,
                    folder=self.folder,
                    public_id=filename.split('.')[0], # Remove extension
                    resource_type="auto"
                ),
                limiter=private_limiter("media", 4),
            )
            url = upload_result.get("secure_url")
            print(f"MediaService: Success! URL: {url}")
            return url
        except Exception as e:
            print(f"MediaService: Cloudinary Upload Error: {e}")
            return None

media_service = MediaService()
