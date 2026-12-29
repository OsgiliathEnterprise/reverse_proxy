Ansible Reverse proxy
=========

* Galaxy: [![Ansible Galaxy](https://img.shields.io/badge/galaxy-tcharl.reverse_proxy-660198.svg?style=flat)](https://galaxy.ansible.com/tcharl/reverse_proxy)
* Lint & requirements: ![Molecule](https://github.com/OsgiliathEnterprise/reverse_proxy/workflows/Molecule/badge.svg)
* Tests: [![Build Status](https://app.travis-ci.com/OsgiliathEnterprise/reverse_proxy.svg?branch=master)](https://travis-ci.com/OsgiliathEnterprise/reverse_proxy)
* Chat: [![Join the chat at https://gitter.im/OsgiliathEnterprise/platform](https://badges.gitter.im/OsgiliathEnterprise/platform.svg)](https://gitter.im/OsgiliathEnterprise/platform?utm_source=badge&utm_medium=badge&utm_campaign=pr-badge&utm_content=badge)

Installs Docker and configures a reverse proxy


```
firewalld_zones:
  - name: public # optional
    nics: # optional, will take all the network interfaces of the machine by default
      - eth0 # optional
    virtual_hosts:
      - name: idm.osgiliath.net # Virual host
        upstream: "idm.internal.osgiliath.net" # upstream server to proxy
        referer_suffix: "/ipa/ui" # referer header suffix
        proto: https # upstream proto
        container: False # proxy container or real VM/bare metal
        gen_certs: True # use letsencrypt to generate frontend certificate
        volumes:
          - "/etc/ipa:/etc/ipa:ro" # additional volumes to mount in proxy
        additional_nginx_headers:
          - "proxy_ssl_trusted_certificate /etc/ipa/ca.crt" # Additional nginx headers
        ports_binding:
          - "80:80" # mandatory for letsencrypt
          - "443:443"
      - name: idm.osgiliath.test
        ports_binding:
          - "80:80" # mandatory for letsencrypt
          - "443:443"
        gen_certs: yes # lets encrypt will take care of certificates
```

Proxying a service hosted on another inventory machine (e.g. a FreeIPA-protected Cockpit):

```
virtual_hosts:
  - name: cockpit.osgiliath.test
    redirect_on_group_machine_ip: cockpit # inventory group (or host) of the backend
    nic_name: ens5 # optional, backend NIC whose IPv4 is used (default: default_ipv4)
    upstream_port: 9090 # optional backend port (default 80, or 443 if proto is https)
    proto: https
```

Tested end-to-end in the [fedora_cockpit molecule scenarios](../tcharl.fedora_cockpit/molecule/default).

Verifying the upstream's TLS certificate (opt-in per vhost; the options below are only read when `verify_upstream_tls` is true):

```
virtual_hosts:
  - name: cockpit.osgiliath.test
    redirect_on_group_machine_ip: cockpit # inventory group (or host) of the backend
    proto: https
    verify_upstream_tls: True # enable upstream certificate verification for this vhost
    proxy_ssl_trusted_certificate: /etc/pki/ca-trust/source/anchors/ipa-ca.pem # CA bundle on the proxy host, staged into the nginx-proxy container at /etc/nginx/certs/<basename>
    upstream_hostname: cockpit.osgiliath.test # SNI + verification name; required for redirect vhosts (their PROXY_PASS targets a socat container IP)
    proxy_streaming: false # optional: opt out of the default streaming behavior
```

With `verify_upstream_tls` enabled the converge fails early if the vhost proto is not `https`, the trust bundle path does not exist on the proxy host, or a redirect vhost declares no `upstream_hostname`. When two vhosts trust different host CA bundles that share the same basename (for example `/etc/ipa/ca.crt` and `/etc/custom/ca.crt`), set `proxy_ssl_trusted_certificate_name` on one of them so their staged filenames under `/etc/nginx/certs/` stay distinct (vhosts sharing the exact same source path share the staged bundle automatically). For hostname-based upstreams `upstream_hostname` defaults to the host part of `upstream`.

**Streaming is enabled by default** when `proxy_streaming` is omitted: the location renders `Upgrade $http_upgrade`, `Connection $proxy_connection`, `proxy_buffering off`, and `proxy_request_buffering off`. The example above explicitly sets `proxy_streaming: false`, so it renders none of those directives; omit the option or set it to `true` to enable streaming. Audit existing vhosts and set `proxy_streaming: false` on any that must retain the previous buffering behavior.

Upstream TLS verification remains independently opt-in. Vhosts without `verify_upstream_tls` render no upstream verification directives and stage no upstream CA bundle, while retaining the default streaming behavior.

Downstream client mTLS and authenticating-proxy identity translation
--------------------------------------------------------------------

Enable `verify_client_tls` with a trusted CA bundle on the proxy host and set
`authenticating_proxy_headers` to translate a verified certificate identity.
`expected_client_issuer_cn` pins the immediate issuer, so a sibling or realm
root CA cannot impersonate the intended identity:

```
virtual_hosts:
  - name: platform.osgiliath.test
    upstream: "127.0.0.1:6443"
    proto: https
    container: false
    gen_certs: false
    verify_client_tls: true
    ssl_client_certificate: /etc/ipa/ca.crt
    ssl_verify_depth: 2
    authenticating_proxy_headers: true
    expected_client_issuer_cn: kubeclusteradm
```

The proxy extracts `CN` and `O` from either RFC 2253 RDN order into
`X-Remote-User` and `X-Remote-Group` (customizable per vhost via
`auth_proxy_user_header`, `auth_proxy_group_header`, and
`auth_proxy_clear_headers_pattern`), removes all client-supplied `X-Remote-*`
headers (including `X-Remote-Extra-*`), and clears `Authorization` for
certificate-authenticated requests. With no client certificate, a non-empty
Bearer token is forwarded while spoofed remote headers are removed. Anonymous
requests get `401`; failed or wrong-issuer certificates get `403`.
Authenticating vhosts require `verify_client_tls: true` and use
`ssl_verify_client optional` so the edge can return those HTTP statuses.
When a global `/etc/nginx/certs/ca.crt` also exists, the role-managed
`<vhost>-client-ca.crt` bundle takes precedence and the upstream template does
not emit a second client-CA directive for that vhost. Other vhosts retain the
global fallback.

The role installs `00-hash.conf` with `variables_hash_bucket_size 256` before
the authentication map fragments. This ordering is required for long generated
variable names; keep the fragment ahead of `10-auth-proxy-*.conf`.

Static upstream client certificates
-----------------------------------

Set both `proxy_ssl_certificate` and `proxy_ssl_certificate_key` to absolute
paths on the proxy host. They are staged as
`<vhost>-upstream-client.crt` (`0644`) and `<vhost>-upstream-client.key`
(`0600`) in the proxy certificate mount and rendered into the upstream TLS
location. The two paths are paired and mutually exclusive with
`ipa_upstream_client_cert`.

FreeIPA-enrolled upstream and frontend certificates
--------------------------------------------------

`ipa_upstream_client_cert` enrolls a clientAuth certificate and exports a
non-rotating service keytab. `ipa_frontend_cert: true` additionally enrolls a
serverAuth fullchain certificate for a non-ACME vhost (`gen_certs: false`),
using `HTTPS/<vhost>` and `ipa_frontend_ca` / `ipa_frontend_profile_id`
(defaulting to `reverse_proxy_ipa_ca_name` /
`reverse_proxy_ipa_certificate_profile`, independent of any dedicated upstream
front-proxy sub-CA):

```
virtual_hosts:
  - name: platform.osgiliath.net
    upstream: "127.0.0.1:6443"
    proto: https
    container: false
    gen_certs: false
    ipa_upstream_client_cert:
      ca: kubernetes-front-proxy-ca
      principal: HTTPS/platform.osgiliath.net
      profile_id: caIPAserviceCert
    ipa_frontend_cert: true
```

Service-principal creation and initial keytab export are delegated to `idm` and
require `reverse_proxy_ipa_admin_password` (or `company_realm_password`);
certificate enrollment on the proxy host authenticates exclusively with the
service keytab (`/etc/reverse-proxy/pki/<vhost>.keytab`, `0600`), never placing
the realm admin password on the edge proxy and validating CA ACL grants at
converge time. An existing keytab is probed with a scratch ticket in root-only
`/run/krb5cc` (`0700`) and re-exported from a `0700` staging tempdir on `idm`
if stale. When both certificate kinds are enabled, the upstream principal must
be `HTTPS/<vhost>` so they share that keytab.

Renewal does not use the admin password: `/etc/reverse-proxy/pki/*.conf`
descriptors drive `reverse-proxy-cert-renew.timer`, which uses each service
keytab, restages the fullchain certificate and key, validates NGINX
configuration, and reloads `nginx-proxy`. Failed renewals return a nonzero unit
status and are retried on a later tick. `reverse_proxy_idm_group`,
`reverse_proxy_idm_domain`, `reverse_proxy_pki_path`,
`reverse_proxy_renewal_state_dir`, and
`reverse_proxy_cert_renewal_threshold_days` control the lifecycle paths and
renewal window. `reverse_proxy_ipa_default_ca_issuer_cn` records the issuer CN
for the default `ipa` CA (normally `Certificate Authority`). The CA ACL must
authorize the service principal and profile for unattended renewal.

Requirements
------------

Like any other platform role, executing `tox -e pipdep` and `tox -e dependency` 

Role Variables
--------------

Take a look at the [molecule tests](./molecule/default/converge.yml) tests and the [default variables](./defaults/main.yml)

Dependencies
------------

[Ansible Container (docker)](https://github.com/OsgiliathEnterprise/ansible-containerization)

License
-------

[Apache-2](https://www.apache.org/licenses/LICENSE-2.0)

Author Information
------------------

* Twitter [@tcharl](https://twitter.com/Tcharl)
* Github [@tcharl](https://github.com/Tcharl)
* LinkedIn [Charlie Mordant](https://www.linkedin.com/in/charlie-mordant-51796a97/)
