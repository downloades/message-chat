import math

def wgs84_to_tm(lat: float, lon: float) -> tuple[float, float]:
    """
    WGS84 (위도, 경도) 좌표를 한국 중부원점 TM 좌표(Bessel 1841 타원체, EPSG:5174 기준)로 변환합니다.
    에어코리아 측정소 조회 API는 주로 이 TM 좌표를 기반으로 가까운 측정소를 검색합니다.
    """
    # 타원체 상수 정의 (Bessel 1841)
    a = 6377397.155
    f = 1.0 / 299.1528128
    b = a * (1.0 - f)
    
    e2 = (a**2 - b**2) / (a**2)
    e_prime2 = (a**2 - b**2) / (b**2)
    
    # 투영 매개변수 (중부원점 - EPSG:5174 기준)
    lat0 = math.radians(38.0)
    lon0 = math.radians(127.00289)  # Bessel 기준 한국 중부원점 경도
    k0 = 1.0
    x0 = 200000.0  # False Easting
    y0 = 500000.0  # False Northing
    
    phi = math.radians(lat)
    lam = math.radians(lon)
    
    # 헬퍼 계산
    n = (a - b) / (a + b)
    A = a * (1.0 - n + (5.0/4.0)*(n**2 - n**3) + (81.0/64.0)*(n**4 - n**5))
    B = (3.0/2.0) * a * (n - n**2 + (7.0/8.0)*(n**3 - n**4) + (55.0/64.0)*n**5)
    C = (15.0/16.0) * a * (n**2 - n**3 + (3.0/4.0)*(n**4 - n**5))
    D = (35.0/48.0) * a * (n**3 - n**4 + (11.0/16.0)*n**5)
    E = (315.0/512.0) * a * (n**4 - n**5)
    
    # 자오선 호 길이 M 계산
    def get_M(p):
        return (A * p 
                - B * math.sin(2.0*p) 
                + C * math.sin(4.0*p) 
                - D * math.sin(6.0*p) 
                + E * math.sin(8.0*p))
                
    M = get_M(phi)
    M0 = get_M(lat0)
    
    d_lam = lam - lon0
    
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    tan_phi = math.tan(phi)
    
    nu = a / math.sqrt(1.0 - e2 * (sin_phi**2))
    rho = a * (1.0 - e2) / math.sqrt((1.0 - e2 * (sin_phi**2))**3)
    
    eta2 = e_prime2 * (cos_phi**2)
    
    # 자오선 호와 투영 공식에 따른 x, y 좌표 산출 (좌표계 정의 상 x가 Easting, y가 Northing)
    # 가로축(Easting) 계산
    T1 = d_lam * cos_phi
    T2 = (d_lam**3 / 6.0) * (cos_phi**3) * (1.0 - tan_phi**2 + eta2)
    T3 = (d_lam**5 / 120.0) * (cos_phi**5) * (5.0 - 18.0*(tan_phi**2) + tan_phi**4 + 14.0*eta2 - 58.0*(tan_phi**2)*eta2)
    x = x0 + k0 * nu * (T1 + T2 + T3)
    
    # 세로축(Northing) 계산
    S1 = M - M0
    S2 = (d_lam**2 / 2.0) * nu * sin_phi * cos_phi
    S3 = (d_lam**4 / 24.0) * nu * sin_phi * (cos_phi**3) * (5.0 - tan_phi**2 + 9.0*eta2 + 4.0*(eta2**2))
    S4 = (d_lam**6 / 720.0) * nu * sin_phi * (cos_phi**5) * (61.0 - 58.0*(tan_phi**2) + tan_phi**4 + 270.0*eta2 - 330.0*(tan_phi**2)*eta2)
    y = y0 + k0 * (S1 + S2 + S3 + S4)
    
    return x, y
