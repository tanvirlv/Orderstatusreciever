"""
receiver.py - Callback Receiver
- Accepts POST /callback with Authorization: Bearer MAIN_AUTH only
- Forwards formatted redemption result to ORDER_STATUS_CHANNEL via bot
"""

import asyncio
import logging
import os
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
import httpx

load_dotenv()

# ============================================================================
# LOGGING
# ============================================================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ============================================================================
# CONFIG
# ============================================================================
MAIN_AUTH            = os.getenv("MAIN_AUTH")
TELEGRAM_BOT_TOKEN   = os.getenv("TELEGRAM_BOT_TOKEN")
ORDER_STATUS_CHANNEL = os.getenv("ORDER_STATUS_CHANNEL")

# ============================================================================
# FASTAPI
# ============================================================================
app = FastAPI(
    title="Callback Receiver",
    description="Receives redemption callbacks and forwards to Telegram ORDER_STATUS_CHANNEL",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================================
# AUTH DEPENDENCY
# ============================================================================
def require_auth(authorization: Optional[str] = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    token = authorization.replace("Bearer ", "").strip()
    if token != MAIN_AUTH:
        raise HTTPException(status_code=401, detail="Invalid token")
    return True

# ============================================================================
# PYDANTIC MODEL - matches what main.py sends
# ============================================================================
class VoucherResult(BaseModel):
    serial:  str
    pin:     str
    product: str
    success: bool
    error:   Optional[str] = None

class CallbackPayload(BaseModel):
    status:          str
    orderid:         str
    playerid:        Optional[str]  = None
    player_name:     Optional[str]  = None
    success_count:   Optional[int]  = None
    total_count:     Optional[int]  = None
    processing_time: Optional[float] = None
    timestamp:       Optional[str]  = None
    vouchers:        Optional[list] = None
    content:         Optional[object] = None
    metadata:        Optional[dict] = None

# ============================================================================
# TELEGRAM SENDER
# ============================================================================
async def send_to_channel(message: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not ORDER_STATUS_CHANNEL:
        logger.warning("⚠️ TELEGRAM_BOT_TOKEN or ORDER_STATUS_CHANNEL not set")
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"

    # Split if too long (Telegram limit 4096)
    chunks = [message[i:i+4000] for i in range(0, len(message), 4000)]

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            for idx, chunk in enumerate(chunks):
                payload = {
                    "chat_id":    ORDER_STATUS_CHANNEL,
                    "text":       chunk,
                    "parse_mode": "HTML"
                }
                resp = await client.post(url, json=payload)
                if resp.status_code != 200:
                    logger.error(f"❌ Telegram error (chunk {idx+1}): {resp.text}")
                    return False
                if len(chunks) > 1 and idx < len(chunks) - 1:
                    await asyncio.sleep(0.4)
        logger.info("✅ Sent to ORDER_STATUS_CHANNEL")
        return True
    except Exception as e:
        logger.error(f"❌ Telegram send error: {e}")
        return False

# ============================================================================
# ENDPOINTS
# ============================================================================

@app.get("/health")
async def health():
    return {
        "status":   "healthy",
        "version":  "1.0.0",
        "telegram": bool(TELEGRAM_BOT_TOKEN),
        "channel":  bool(ORDER_STATUS_CHANNEL)
    }


@app.post("/callback", dependencies=[Depends(require_auth)])
async def receive_callback(data: CallbackPayload):
    """
    Receive redemption callback from main.py and forward raw JSON to ORDER_STATUS_CHANNEL.
    Requires: Authorization: Bearer MAIN_AUTH
    """
    import json

    logger.info(f"📥 Callback received — Order: {data.orderid}, Status: {data.status}")

    # Dump full payload exactly as received, pretty printed
    raw_json = json.dumps(data.dict(), indent=2, ensure_ascii=False)
    message  = f"<pre>{raw_json}</pre>"

    sent = await send_to_channel(message)

    if not sent:
        logger.error(f"❌ Failed to forward Order {data.orderid} to Telegram")
        return {"received": True, "forwarded": False, "orderid": data.orderid}

    return {"received": True, "forwarded": True, "orderid": data.orderid}


# ============================================================================
# STARTUP
# ============================================================================

@app.on_event("startup")
async def startup():
    logger.info("🚀 Callback Receiver starting...")
    if not MAIN_AUTH:
        logger.warning("⚠️  MAIN_AUTH not set — all requests will be rejected!")
    if not TELEGRAM_BOT_TOKEN:
        logger.warning("⚠️  TELEGRAM_BOT_TOKEN not set — cannot forward to Telegram!")
    if not ORDER_STATUS_CHANNEL:
        logger.warning("⚠️  ORDER_STATUS_CHANNEL not set — cannot forward to Telegram!")
    logger.info("✅ Callback Receiver ready")


# ============================================================================
# RUN
# ============================================================================

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8001))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
