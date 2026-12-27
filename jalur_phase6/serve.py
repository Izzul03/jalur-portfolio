"""Local preview only; no model runtime or external service."""
import uvicorn
if __name__=='__main__':
    uvicorn.run("jalur_phase6.app:app",host="127.0.0.1",port=8764,workers=1,proxy_headers=False,access_log=False,server_header=False,limit_concurrency=16)
