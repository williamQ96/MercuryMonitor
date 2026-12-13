"""Alternative to embedding routes in an existing same-LAN gateway."""
import argparse
import ipaddress
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

from .routes import respond

PRIVATE=[ipaddress.ip_network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")]


def main():
    parser=argparse.ArgumentParser(description="Mercury Monitor read-only LAN gateway")
    parser.add_argument("--interface",type=ipaddress.IPv4Interface,required=True,help="private IPv4/prefix")
    parser.add_argument("--data",type=Path,required=True,help="snapshot directory")
    args=parser.parse_args()
    network=args.interface.network
    if not any(network.subnet_of(n) for n in PRIVATE) or network.prefixlen<24:
        parser.error("Use a private LAN interface and subnet of /24 or smaller.")
    if not args.data.is_dir():
        parser.error("Create the local snapshot directory first.")

    class Server(ThreadingHTTPServer):
        def verify_request(self,request,client_address):
            return ipaddress.ip_address(client_address[0]) in network

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if not respond(self,args.data):
                self.send_error(404)

        def log_message(self,*args):
            pass

    with Server((str(args.interface.ip),18787),Handler) as server:
        server.serve_forever()


if __name__=="__main__":
    main()
