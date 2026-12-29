"""Compatibility entry for the explicitly selected v7 profile."""
import sys
from pathlib import Path

if __name__=='__main__':
    if sys.argv[1:]!=['--stdio']:
        sys.exit('Use desk_mcp.py --stdio')
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import jarvis_mcp
    jarvis_mcp.SERVER_NAME='desk_native'
    jarvis_mcp.serve(sys.stdin.buffer,sys.stdout.buffer)
