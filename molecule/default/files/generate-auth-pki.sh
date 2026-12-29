#!/bin/bash
set -euo pipefail

domain="${1:-proxy.test}"

base=/tmp/reverse-proxy-auth
pki="$base/pki"
mkdir -p "$pki" "$base/backend"
cd "$pki"

cat > ca.ext <<'EOF'
basicConstraints=critical,CA:TRUE
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
cat > leaf.ext <<'EOF'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth,clientAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF

openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
  -subj '/CN=Auth Test Root' \
  -addext 'basicConstraints=critical,CA:TRUE' \
  -addext 'keyUsage=critical,keyCertSign,cRLSign' \
  -keyout root.key -out root.crt

make_ca() {
  local name="$1"
  local common_name="$2"
  local serial="$3"
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$common_name" \
    -keyout "$name.key" -out "$name.csr"
  openssl x509 -req -in "$name.csr" -CA root.crt -CAkey root.key \
    -set_serial "$serial" -days 3650 -extfile ca.ext -out "$name.crt"
}

make_leaf() {
  local name="$1"
  local subject="$2"
  local ca="$3"
  local serial="$4"
  openssl req -newkey rsa:2048 -nodes -subj "$subject" \
    -keyout "$name.key" -out "$name.csr"
  openssl x509 -req -in "$name.csr" -CA "$ca.crt" -CAkey "$ca.key" \
    -set_serial "$serial" -days 3650 -extfile leaf.ext -out "$name.crt"
}

make_ca expected-ca kubeclusteradm 1001
make_ca wrong-ca sibling-ca 1002
# Deliberately put O before CN to exercise RDN-order-independent extraction.
make_leaf valid-client '/O=system:masters/CN=kubeclusteradm' expected-ca 1003
make_leaf valid-client-rdn-first '/CN=kubeclusteradm/O=system:masters' expected-ca 1004
make_leaf wrong-client '/CN=wrong/O=system:masters' wrong-ca 1005
make_leaf frontend '/CN=auth.${domain}' root 1006
make_leaf backend '/CN=auth-backend' root 1007

cat > frontend.ext <<EOF
subjectAltName=DNS:auth.${domain}
EOF
cat > backend.ext <<'EOF'
subjectAltName=DNS:auth-backend
EOF
# Re-issue the two server certificates with their SAN extensions.
openssl x509 -req -in frontend.csr -CA root.crt -CAkey root.key \
  -set_serial 1008 -days 3650 -extfile frontend.ext -out frontend.crt
openssl x509 -req -in backend.csr -CA root.crt -CAkey root.key \
  -set_serial 1009 -days 3650 -extfile backend.ext -out backend.crt

cat valid-client.crt expected-ca.crt > valid-client-fullchain.crt
cat valid-client-rdn-first.crt expected-ca.crt > valid-client-rdn-first-fullchain.crt
cat wrong-client.crt wrong-ca.crt > wrong-client-fullchain.crt
chmod 0600 ./*.key
chmod 0644 ./*.crt
touch .complete
