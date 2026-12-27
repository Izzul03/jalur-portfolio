"""Fixed, loopback-only Phase 3 launcher; never changes existing Phase 2 launcher."""
import uvicorn
def server():
    return uvicorn.Server(uvicorn.Config("jalur_phase3.api:app",host="127.0.0.1",port=8764,workers=1,proxy_headers=False,access_log=False,server_header=False,limit_concurrency=16))
if __name__=="__main__":server().run()
