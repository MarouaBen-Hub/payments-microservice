"""Independent Payments check on Docker Desktop. No team credentials required."""
import argparse
import json
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
NS = "payments-test"
LABEL = "payments-local-test"
K = ["kubectl", "--context=docker-desktop", "-n", NS]


def run(*args, data=None):
    return subprocess.run([*K, *args], input=data, stdout=subprocess.PIPE,
                          encoding="utf-8", check=True).stdout.strip()


def apply(*objects):
    for obj in objects:
        print(run("apply", "-f", "-", data=json.dumps(obj)))


def manifests():
    deployment, service, hpa = yaml.safe_load_all((HERE / "payments.yaml").read_text())
    spec = deployment["spec"]["template"]["spec"]
    app = spec["containers"][0]
    # Only change the in-memory copy. Keep the production manifest intact.
    del spec["volumes"], app["volumeMounts"]
    app["env"] = [{"name": "REQUIRE_JWT", "value": "false"},
                  {"name": "KAFKA_CONSUME_ORDER_CANCELLED", "value": "false"},
                  {"name": "ORDERS_URL", "value": "http://fixtures:8084"}]
    password = secrets.token_hex(16)
    secret = dict(apiVersion="v1", kind="Secret", metadata=dict(name="payments-config"),
                  stringData=dict(DATABASE_URL=f"postgresql://payments:{password}@fixtures:5432/payments_db",
                                  POSTGRES_PASSWORD=password))
    mock = dict(apiVersion="v1", kind="ConfigMap", metadata=dict(name="mock-orders"),
                data={"demo_orders.py": (HERE.parent / "demo_orders.py").read_text(encoding="utf-8")})
    db = dict(name="db", image="postgres:16-alpine",
              env=[dict(name="POSTGRES_USER", value="payments"), dict(name="POSTGRES_DB", value="payments_db"),
                   dict(name="POSTGRES_PASSWORD", valueFrom=dict(secretKeyRef=dict(
                       name="payments-config", key="POSTGRES_PASSWORD")))],
              readinessProbe={"exec": dict(command=["pg_isready", "-U", "payments", "-d", "payments_db"]),
                              "periodSeconds": 3})
    order = dict(name="orders", image=app["image"],
                 command=["uvicorn", "demo_orders:app", "--app-dir", "/mock", "--host", "0.0.0.0", "--port", "8084"],
                 volumeMounts=[dict(name="mock", mountPath="/mock", readOnly=True)],
                 readinessProbe=dict(httpGet=dict(path="/api/orders/order-123", port=8084), periodSeconds=3))
    fixtures = dict(apiVersion="v1", kind="Pod", metadata=dict(name="fixtures", labels=dict(app="fixtures")),
                    spec=dict(automountServiceAccountToken=False, containers=[db, order],
                              volumes=[dict(name="mock", configMap=dict(name="mock-orders"))]))
    ports = dict(apiVersion="v1", kind="Service", metadata=dict(name="fixtures"),
                 spec=dict(selector=dict(app="fixtures"),
                           ports=[dict(name="db", port=5432), dict(name="orders", port=8084)]))
    return (secret, mock, fixtures, ports), (deployment, service), hpa


def ready():
    end = time.monotonic() + 240
    while time.monotonic() < end:
        pods = json.loads(run("get", "pods", "-l", "app=payments", "-o", "json"))["items"]
        ips = {p["metadata"]["name"]: p["status"]["podIP"] for p in pods
               if not p["metadata"].get("deletionTimestamp") and any(
                   c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))}
        if len(ips) == 3:
            print("3 Pods prêts", ips)
            return ips
        time.sleep(3)
    raise RuntimeError("Trois Pods attendus. Vérifier les événements du namespace payments-test.")


def probe(code):
    print(run("exec", "-i", "fixtures", "-c", "orders", "--", "python", "-",
              data="import httpx, time\nbase='http://payments:8085/api/payments'\n" + code))


def nginx(ips=None):
    shell = shutil.which("pwsh") or "powershell"
    subprocess.run([shell, "-NoProfile", "-File", str(HERE / "nginx.ps1"), "-Namespace", NS,
                    "-Context", "docker-desktop", *([] if ips else ["-UseService"])], check=True)
    if ips is None:
        probe("r=httpx.get('http://payments-nginx:8080/live'); r.raise_for_status(); print('NGINX via Service', r.status_code)")
        return
    probe(f"expected = {set(ips.values())!r}\n" + """
from collections import Counter
counts = Counter()
time.sleep(3)
with httpx.Client() as client:
    for _ in range(60):
        r = client.get('http://payments-nginx:8080/live')
        r.raise_for_status()
        counts[r.headers['X-Payments-Pod'].split(':')[0]] += 1
print('NGINX, 60 requêtes', counts)
assert set(counts) == expected
""")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["check", "test", "hpa", "clean"])
    mode = parser.parse_args().mode
    fixtures, resources, hpa = manifests()
    if mode == "check":
        assert resources[0]["spec"]["replicas"] == 3
        assert resources[1]["spec"]["selector"] == resources[0]["spec"]["selector"]["matchLabels"]
        assert hpa["spec"]["scaleTargetRef"]["name"] == resources[0]["metadata"]["name"]
        assert len(list(yaml.safe_load_all((HERE / "nginx.yaml").read_text()))) == 2
        json.dumps([fixtures, resources, hpa])
        print("Configuration de test générée hors cluster. Aucun déploiement.")
        return
    current = run("get", "namespace", NS, "--ignore-not-found", "-o", "json")
    if mode == "test":
        if current:
            sys.exit("Namespace déjà présent. Vérifier son contenu avant de relancer.")
        print(run("create", "namespace", NS))
        print(run("label", "namespace", NS, f"purpose={LABEL}"))
        apply(*fixtures)
        print(run("wait", "pod/fixtures", "--for=condition=Ready", "--timeout=300s"))
        apply(*resources)
        ips = ready()
        probe("""
time.sleep(3)
body = dict(orderId="order-123", method="CARD")
r = httpx.post(base, json=body, timeout=20)
assert r.status_code == 201 and r.json()['status'] == 'SUCCESS' and r.json()['amount'] == 249.9, r.text
assert httpx.post(base, json=body).status_code == 409
print('Paiement 201, montant 249.90, doublon 409')
""")
        nginx(ips)
        victim = next(iter(ips))
        print(run("delete", "pod", victim, "--timeout=90s"))
        new = ready()
        assert victim not in new
        for ip in new.values():
            probe(f"r=httpx.get('http://{ip}:8085/api/payments/order/order-123')\n"
                  "assert r.status_code==200 and r.json()['status']=='SUCCESS'\nprint(r.json()['id'])")
        nginx(new)
        print("Test réussi. Les ressources restent dans payments-test pour inspection.")
        return
    if not current or json.loads(current)["metadata"].get("labels", {}).get("purpose") != LABEL:
        sys.exit("Namespace de démonstration introuvable.")
    if mode == "clean":
        print(run("delete", "namespace", NS, "--timeout=180s"))
    else:
        print(run("top", "pods"))
        nginx()
        apply(hpa)
        print(run("get", "hpa"))


if __name__ == "__main__":
    main()
