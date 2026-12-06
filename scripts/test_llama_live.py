"""Quick diagnostic script for llama-server router mode + RTX 4050 VRAM."""
from __future__ import annotations
import subprocess
import time
import httpx


def vram() -> str:
    try:
        return subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader"]
        ).decode().strip()
    except Exception:
        return "n/a"


def wait_loaded(client: httpx.Client, base: str, model_id: str, timeout: float = 35.0) -> dict:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        r = client.get(f"{base}/models")
        if r.status_code == 200:
            for m in r.json().get("data", []):
                if m.get("id") == model_id:
                    st = (m.get("status") or {}).get("value")
                    if st == "loaded":
                        return {"loaded": True, "ms": round((time.perf_counter() - t0) * 1000, 1), "status": m.get("status")}
                    if st == "failed":
                        return {"loaded": False, "ms": round((time.perf_counter() - t0) * 1000, 1), "status": m.get("status")}
        time.sleep(0.4)
    return {"loaded": False, "timeout": True}


def main() -> None:
    base = "http://127.0.0.1:8089"
    c = httpx.Client(timeout=60.0, trust_env=False)
    print("VRAM_BASE:", vram())
    print("INITIAL /models:", c.get(f"{base}/models").json())

    for mid, prompt in [
        ("qwen35-0.8b-cpu", "Balas JSON dengan key risk dan reason untuk pesan: Halo kak cek pesanan."),
        ("qwen35-4b", "Ekstrak order_id dari pesan: Kak pesanan INV-1029 blm nyampe. Balas JSON."),
        ("qwen35-2b", "Klasifikasi intent pesan: mau retur barang rusak. Balas JSON."),
    ]:
        print(f"\n--- Loading {mid} ---")
        lr = c.post(f"{base}/models/load", json={"model": mid})
        print("POST /models/load:", lr.status_code, lr.text[:200])
        st = wait_loaded(c, base, mid)
        print("WAIT_LOADED:", st, "VRAM:", vram())
        if st.get("loaded"):
            t0 = time.perf_counter()
            cr = c.post(
                f"{base}/v1/chat/completions",
                json={
                    "model": mid,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 80,
                    "temperature": 0.1,
                    "chat_template_kwargs": {"enable_thinking": False},
                    "response_format": {"type": "json_object"},
                },
            )
            dt = round((time.perf_counter() - t0) * 1000, 1)
            print(f"CHAT {mid} ({cr.status_code}, {dt}ms):", cr.text[:300])


if __name__ == "__main__":
    main()
