from redis import Redis


def check_login_rate(redis: Redis, email: str, ip: str, limit: int) -> bool:
    """Count this attempt against the email/IP window; False when over the limit."""
    key = f"login:rate:{email}:{ip}"
    count = redis.incr(key)
    if count == 1:
        redis.expire(key, 60)
    return count <= limit
