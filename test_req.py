import httpx
import asyncio
import json

async def main():
    async with httpx.AsyncClient() as client:
        r = await client.post(
            "http://127.0.0.1:5173/api/ayesha/therapy-fit/bundle?level=l1&efficacy_mode=comprehensive",
            json={}
        )
        if r.status_code != 200:
            print("Error: ", r.status_code, r.text)
            return
        data = r.json()
        drugs = data.get("levels", {}).get("L1", {}).get("efficacy", {}).get("drugs", [])
        for d in drugs:
            if d["name"].lower() == "paclitaxel":
                print("FOUND PACLITAXEL:")
                print("Citations_Count:", d.get("citations_count"))
                print("Evidence Tier:", d.get("evidence_tier"))
                print("Label Status:", d.get("label_status"))
                print("Badges:", d.get("badges"))
                print("Rationale:", d.get("rationale"))
                break

if __name__ == "__main__":
    asyncio.run(main())
