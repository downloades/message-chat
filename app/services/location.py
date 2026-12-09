import logging
import httpx

logger = logging.getLogger(__name__)

async def geocode_address(address: str) -> tuple[float, float, str] | None:
    """
    주소 문자열을 입력받아 OpenStreetMap Nominatim API를 통해 위도, 경도, 그리고 정제된 주소명을 반환합니다.
    """
    url = "https://nominatim.openstreetmap.org/search"
    params = {
        "q": address,
        "format": "json",
        "limit": 1,
        "accept-language": "ko"
    }
    headers = {
        "User-Agent": "TelegramSchoolBot/1.0 (contact: github_or_email)"
    }
    
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, params=params, headers=headers)
            if response.status_code != 200:
                logger.error(f"Nominatim Geocode API Error: {response.status_code}")
                return None
            
            data = response.json()
            if not data:
                return None
                
            lat = float(data[0]["lat"])
            lon = float(data[0]["lon"])
            display_name = data[0]["display_name"]
            
            return lat, lon, display_name
            
    except Exception as e:
        logger.exception("geocode_address 도중 예외가 발생했습니다.")
        return None

async def reverse_geocode(lat: float, lon: float) -> str | None:
    """
    위도, 경도를 기반으로 한글 주소명을 반환합니다. (역지오코딩)
    """
    url = "https://nominatim.openstreetmap.org/reverse"
    params = {
        "lat": lat,
        "lon": lon,
        "format": "json",
        "accept-language": "ko"
    }
    headers = {
        "User-Agent": "TelegramSchoolBot/1.0 (contact: github_or_email)"
    }
    
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, params=params, headers=headers)
            if response.status_code != 200:
                logger.error(f"Nominatim Reverse Geocode API Error: {response.status_code}")
                return None
            
            data = response.json()
            if not data:
                return None
            
            address = data.get("address", {})
            # 한국 주소 포맷에 맞춰 시도, 시군구, 읍면동 추출
            city = address.get("city") or address.get("province") or address.get("city_district") or ""
            borough = address.get("borough") or address.get("suburb") or address.get("district") or ""
            neighbourhood = address.get("neighbourhood") or address.get("town") or address.get("village") or ""
            
            parts = [p for p in [city, borough, neighbourhood] if p]
            if parts:
                return " ".join(parts)
            
            return data.get("display_name", f"{lat:.4f}, {lon:.4f}")
            
    except Exception as e:
        logger.exception("reverse_geocode 도중 예외가 발생했습니다.")
        return None
