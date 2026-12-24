"""Stand-in for openconnect: mimics its prompts on stdout and reads answers from stdin."""

import sys
import time

scenario, record = sys.argv[1], sys.argv[2]
args = sys.argv[3:]


def ask(prompt):
    sys.stdout.write(prompt)
    sys.stdout.flush()
    return sys.stdin.readline().rstrip("\n")


def save(text):
    with open(record, "w", encoding="utf-8") as fh:
        fh.write(text)


print("POST https://vpn.example.com/remote/logincheck", flush=True)
if scenario == "cert":
    print('Certificate from VPN server "vpn.example.com" failed verification.', flush=True)
    print("To trust this server in future, perhaps add this to your command line:", flush=True)
    print("    --servercert pin-sha256:" + "A" * 43 + "=", flush=True)
    save("answer=" + ask("Enter 'yes' to accept, 'no' to abort; anything else to view: "))
    sys.exit(1)

password = ask("Password: ")
if scenario == "badpass":
    save(f"password={password}")
    print("Login failed.", flush=True)
    sys.exit(1)

code = ask("Please enter your token code: ")
save(f"password={password}\ncode={code}\nargv={' '.join(args)}")
if scenario == "badotp":
    ask("Please enter your token code: ")
    sys.exit(1)

print("Connected as 10.9.8.7, using SSL, with DTLS disabled", flush=True)
while sys.stdin.readline():
    pass
time.sleep(60)
