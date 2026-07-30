"""
CrisPRO Demo Backend — minimal FastAPI app for YC demo
Only loads the 8D trial simulator demo router.
No heavy ML dependencies, no auth required.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.routers import demo as demo_router

app = FastAPI(
    title="CrisPRO 8D Trial Simulator",
    description="AI-Powered R&D De-risking Platform — Demo",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(demo_router.router)

@app.get("/health")
async def health():
    return {"status": "ok", "service": "crispro-demo"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
