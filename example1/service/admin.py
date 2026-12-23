import argparse
import secrets
import string
import sys

import db


def new_key():
    chars = string.ascii_letters + string.digits
    return "tm_live_" + "".join(secrets.choice(chars) for _ in range(24))


def main():
    p = argparse.ArgumentParser(prog="admin.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add-business", help="add a business and print its access key")
    a.add_argument("name")
    a.add_argument("type", choices=["clinic", "salon"])
    for cmd, text in [("rotate-key", "print a new access key; the old one stops working"),
                      ("unsync", "stop showing the business's bookings"),
                      ("resync", "show the business's bookings again")]:
        sub.add_parser(cmd, help=text).add_argument("name")
    sub.add_parser("list", help="list businesses")
    args = p.parse_args()

    try:
        if args.cmd == "add-business":
            key = new_key()
            db.add_business(args.name, args.type, key)
            print(key)
        elif args.cmd == "rotate-key":
            key = new_key()
            db.set_key(args.name, key)
            print(key)
        elif args.cmd in ("unsync", "resync"):
            db.set_synced(args.name, args.cmd == "resync")
            print(f"{args.name}: {'synced' if args.cmd == 'resync' else 'not synced'}")
        elif args.cmd == "list":
            for b in db.list_businesses():
                print(f"{b['name']}\t{b['type']}\t{'synced' if b['synced'] else 'not synced'}")
    except (db.NotFound, db.Invalid) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
