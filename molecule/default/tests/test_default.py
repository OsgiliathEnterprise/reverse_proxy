"""Role testing files using testinfra."""

import json
import os

DOMAIN = os.environ.get("MOLECULE_DOMAIN", "proxy.test")
LONG_AUTH_NAME = f"auth-with-a-very-long-virtual-host-name.{DOMAIN}"


def test_docker_is_installed(host):
    with host.sudo():
        command = """systemctl status docker.service | \
        grep -c 'active (running)'"""
        cmd = host.run(command)
    assert '1' in cmd.stdout


def test_nginx_proxy_is_installed(host):
    with host.sudo():
        command = """docker inspect --format '{{.State.Running}}' \
        nginx-proxy nginx-proxy-docker-gen | grep -c '^true$'"""
        cmd = host.run(command)
    assert cmd.stdout.strip() == '2'


def test_nginx_proxy_port_is_opened(host):
    with host.sudo():
        cmd = host.run("docker port nginx-proxy 80/tcp")
    assert cmd.stdout.strip() == "0.0.0.0:80"


def test_socat_container_for_group_ip_is_present(host):
    with host.sudo():
        command = f"""
            docker container inspect groupip.{DOMAIN} | \
            grep -c 'VIRTUAL_HOST=groupip.{DOMAIN}'
        """
        cmd = host.run(command)
    assert '1' in cmd.stdout


def test_socat_container_for_external_vm_is_present(host):
    with host.sudo():
        command = """
            docker container inspect externalvm.osgiliath.net | \
            grep -c 'VIRTUAL_HOST=externalvm.osgiliath.net'
        """
        cmd = host.run(command)
    assert '1' in cmd.stdout


def test_additional_volume_is_mounted_in_nginx_proxy(host):
    with host.sudo():
        command = """
            docker container inspect nginx-proxy | \
            grep -c '\"Source\": \"/etc/ipa\"'
        """
        cmd = host.run(command)
    assert '1' in cmd.stdout


def test_nginx_proxy_vhost_files_are_present(host):
    with host.sudo():
        command = """
            ls /usr/share/dockerdata/nginx/vhost.d | \
            grep -c 'externalvm.osgiliath.net_location'
        """
        cmd = host.run(command)
    assert '1' in cmd.stdout


def test_nginx_proxy_vhost_files_contains_target(host):
    vhosts_dir = "/usr/share/dockerdata/nginx/vhost.d"
    with host.sudo():
        content = host.file(
            vhosts_dir + "/externalvm.osgiliath.net_location"
        ).content.decode()
    assert "proxy_set_header Host idm.internal.osgiliath.net;" in content
    assert "proxy_ssl_name idm.internal.osgiliath.net;" in content
    assert "proxy_ssl_verify_depth 2;" in content
    assert content.count("proxy_buffering") == 1
    assert content.count("Connection ") == 1
    assert 'proxy_set_header Connection "upgrade";' in content
    assert "Upgrade $http_upgrade;" in content
    assert "proxy_request_buffering off;" in content
    assert "__omit_place_holder__" not in content


def test_location_template_defaults_and_overrides(host):
    vhosts_dir = "/usr/share/dockerdata/nginx/vhost.d"
    with host.sudo():
        streaming = host.file(
            vhosts_dir + f"/streaming.{DOMAIN}_location"
        ).content.decode()
        groupip = host.file(
            vhosts_dir + f"/groupip.{DOMAIN}_location"
        ).content.decode()
        buffered = host.file(
            vhosts_dir + f"/buffered.{DOMAIN}_location"
        ).content.decode()
    assert "client_max_body_size 0;" in streaming
    assert "proxy_read_timeout 3600;" in streaming
    assert "proxy_send_timeout 3600;" in streaming
    assert "proxy_ssl_verify_depth 3;" in streaming
    assert "Upgrade $http_upgrade;" in streaming
    assert "Connection $proxy_connection;" in streaming
    assert "proxy_buffering         off;" in streaming
    assert "proxy_request_buffering off;" in streaming
    assert "$connection_upgrade" not in streaming
    assert (
        "proxy_set_header Referer https://idm.internal.osgiliath.net;"
        in streaming
    )
    assert "__omit_place_holder__" not in streaming
    assert "client_max_body_size 200M;" in groupip
    assert "proxy_read_timeout 900;" in groupip
    assert "proxy_send_timeout 100;" in groupip
    assert "proxy_ssl_verify_depth" not in groupip
    assert "Upgrade $http_upgrade;" in groupip
    assert "Connection $proxy_connection;" in groupip
    assert "proxy_buffering         off;" in groupip
    assert "proxy_request_buffering off;" in groupip
    assert "$connection_upgrade" not in groupip
    assert "__omit_place_holder__" not in groupip
    assert "Upgrade $http_upgrade;" not in buffered
    assert "Connection $proxy_connection;" not in buffered
    assert "proxy_buffering" not in buffered
    assert "proxy_request_buffering" not in buffered
    assert "$connection_upgrade" not in buffered


def test_upstream_tls_verification_remains_opt_in(host):
    name = f"groupip.{DOMAIN}"
    vhosts_dir = "/usr/share/dockerdata/nginx/vhost.d"
    with host.sudo():
        location = host.file(
            vhosts_dir + f"/{name}_location"
        ).content.decode()
        metadata = json.loads(
            host.file(
                "/usr/share/dockerdata/nginx/vhosts.meta.d/%s.json" % name
            ).content.decode()
        )
    for directive in (
        "proxy_ssl_verify",
        "proxy_ssl_trusted_certificate",
        "proxy_ssl_server_name",
        "proxy_ssl_name",
    ):
        assert directive not in location
    assert metadata["upstream_ca_staged"] == ""
    assert metadata["upstream_ca_source"] == ""
    assert "Upgrade $http_upgrade;" in location
    assert "Connection $proxy_connection;" in location
    assert "proxy_buffering         off;" in location
    assert "proxy_request_buffering off;" in location


def test_docker_interface_is_configured_in_firewalld(host):
    command = """
        sudo firewall-cmd --list-all --zone=docker | \
        grep -c 'docker0'
    """
    cmd = host.run(command)
    assert '1' in cmd.stdout


def _inspect_container(host, name):
    with host.sudo():
        output = host.run("docker inspect %s" % name).stdout
    return json.loads(output)[0]


def test_socat_containers_have_deterministic_internal_only_ports(host):
    for name in (
        f"groupip.{DOMAIN}",
        "externalvm.osgiliath.net",
        f"streaming.{DOMAIN}",
        f"auth.{DOMAIN}",
    ):
        container = _inspect_container(host, name)
        env = container["Config"]["Env"]
        virtual_port = next(
            item.split("=", 1)[1]
            for item in env
            if item.startswith("VIRTUAL_PORT=")
        )
        assert virtual_port.isdigit()
        assert 10000 <= int(virtual_port) <= 65000
        command = " ".join(container["Config"]["Cmd"])
        assert "tcp-listen:%s" % virtual_port in command
        assert "%s/tcp" % virtual_port in container["Config"]["ExposedPorts"]
        assert not (container["HostConfig"].get("PortBindings") or {})


def test_second_converge_preserves_socat_container_ids(host):
    with host.sudo():
        snapshot = json.loads(
            host.file("/tmp/reverse-proxy-socat-ids.json").content.decode()
        )
    expected_ids = {
        item["Name"].lstrip("/"): item["Id"] for item in snapshot
    }
    for name in (
        f"groupip.{DOMAIN}",
        "externalvm.osgiliath.net",
        f"streaming.{DOMAIN}",
        f"auth.{DOMAIN}",
    ):
        assert _inspect_container(host, name)["Id"] == expected_ids[name]


def test_earlier_vhost_invocation_state_is_preserved(host):
    proxy = _inspect_container(host, "nginx-proxy")
    mount_destinations = {mount["Destination"] for mount in proxy["Mounts"]}
    assert "/mnt/groupip-fixture" in mount_destinations
    assert "/etc/ipa" in mount_destinations
    for name in (
        f"groupip.{DOMAIN}",
        "externalvm.osgiliath.net",
        f"streaming.{DOMAIN}",
        f"auth.{DOMAIN}",
    ):
        assert host.file(
            "/usr/share/dockerdata/nginx/vhosts.meta.d/%s.json" % name
        ).exists
        assert host.file(
            "/usr/share/dockerdata/nginx/vhost.d/%s_location" % name
        ).exists


def test_absent_vhost_removes_persisted_state_and_container(host):
    name = f"removed.{DOMAIN}"
    assert not host.file(
        "/usr/share/dockerdata/nginx/vhosts.meta.d/%s.json" % name
    ).exists
    assert not host.file(
        "/usr/share/dockerdata/nginx/vhost.d/%s" % name
    ).exists
    assert not host.file(
        "/usr/share/dockerdata/nginx/vhost.d/%s_location" % name
    ).exists
    with host.sudo():
        result = host.run("docker inspect %s" % name)
    assert result.rc != 0


def test_client_tls_ca_is_staged_and_rendered(host):
    vhosts_dir = "/usr/share/dockerdata/nginx/vhost.d"
    ca_path = (
        "/usr/share/dockerdata/nginx/pki/"
        f"streaming.{DOMAIN}-client-ca.crt"
    )
    with host.sudo():
        streaming = host.file(
            vhosts_dir + f"/streaming.{DOMAIN}"
        ).content.decode()
        groupip = host.file(
            vhosts_dir + f"/groupip.{DOMAIN}"
        ).content.decode()
        ca_mode = host.run("stat -c '%%a' %s" % ca_path).stdout.strip()
    assert "ssl_client_certificate /etc/nginx/certs/" in streaming
    assert f"streaming.{DOMAIN}-client-ca.crt;" in streaming
    assert "ssl_verify_client optional;" in streaming
    assert "ssl_verify_depth 2;" in streaming
    assert "ssl_client_certificate" not in groupip
    assert ca_mode == "644"


def _https_server_block(config, hostname):
    for block in config.split("server {"):
        if f"server_name {hostname};" in block and "listen 443 ssl" in block:
            return block
    raise AssertionError(f"HTTPS server block not found for {hostname}")


def test_global_ca_and_multiple_auth_vhosts_render_valid_config(host):
    with host.sudo():
        config = host.file(
            "/usr/share/dockerdata/nginx/conf.d/default.conf"
        ).content.decode()
        hash_config = host.file(
            "/usr/share/dockerdata/nginx/conf.d/00-hash.conf"
        ).content.decode()
        long_map = host.file(
            "/usr/share/dockerdata/nginx/conf.d/"
            f"10-auth-proxy-{LONG_AUTH_NAME}.conf"
        ).content.decode()
        vhost_fragments = {
            name: host.file(
                f"/usr/share/dockerdata/nginx/vhost.d/{name}"
            ).content.decode()
            for name in (
                f"auth.{DOMAIN}",
                LONG_AUTH_NAME,
                f"streaming.{DOMAIN}",
            )
        }
        nginx_test = host.run("docker exec nginx-proxy nginx -t")
    proxy = _inspect_container(host, "nginx-proxy")

    for name, fragment in vhost_fragments.items():
        block = _https_server_block(config, name)
        effective_config = block + fragment
        assert "ssl_client_certificate /etc/nginx/certs/ca.crt;" not in block
        assert effective_config.count("ssl_client_certificate") == 1
        assert (
            f"ssl_client_certificate /etc/nginx/certs/{name}-client-ca.crt;"
            in effective_config
        )
        assert "ssl_verify_client optional;" in effective_config

    fallback = _https_server_block(config, "externalvm.osgiliath.net")
    assert "ssl_client_certificate /etc/nginx/certs/ca.crt;" in fallback
    assert "auth_edge_status_" in long_map
    assert "variables_hash_bucket_size 256;" in hash_config
    assert "variables_hash_bucket_size" not in config
    assert nginx_test.rc == 0
    assert proxy["State"]["Running"] is True


def _auth_request(host, extra_args=()):
    import shlex

    response = "/tmp/reverse-proxy-auth-response"
    with host.sudo():
        host.run("rm -f %s" % response)
        command = [
            "curl",
            "-sS",
            "--max-time",
            "30",
            "--retry",
            "5",
            "--retry-all-errors",
            "--retry-delay",
            "1",
            "--cacert",
            "/tmp/reverse-proxy-auth/pki/root.crt",
            "--resolve",
            f"auth.{DOMAIN}:443:127.0.0.1",
            "-o",
            response,
            "-w",
            "%{http_code}",
            *extra_args,
            f"https://auth.{DOMAIN}/",
        ]
        result = host.run(shlex.join(command))
        body = host.run("cat %s" % response).stdout
    return result, body


def test_auth_proxy_socket_is_only_on_generator(host):
    proxy = _inspect_container(host, "nginx-proxy")
    generator = _inspect_container(host, "nginx-proxy-docker-gen")
    proxy_sources = {mount["Source"] for mount in proxy["Mounts"]}
    generator_sources = {mount["Source"] for mount in generator["Mounts"]}
    assert "/var/run/docker.sock" not in proxy_sources
    assert "/var/run/docker.sock" in generator_sources


def test_auth_maps_and_location_are_rendered(host):
    with host.sudo():
        maps = host.file(
            "/usr/share/dockerdata/nginx/conf.d/"
            f"10-auth-proxy-auth.{DOMAIN}.conf"
        ).content.decode()
        location = host.file(
            f"/usr/share/dockerdata/nginx/vhost.d/auth.{DOMAIN}_location"
        ).content.decode()
        server = host.file(
            f"/usr/share/dockerdata/nginx/vhost.d/auth.{DOMAIN}"
        ).content.decode()
    assert "map \"$ssl_client_verify:$ssl_client_i_dn\"" in maps
    assert "CN=kubeclusteradm" in maps
    assert "more_clear_input_headers 'X-Remote-*';" in location
    assert "proxy_set_header X-Remote-User $auth_user_" in location
    assert "proxy_set_header X-Remote-Group $auth_group_" in location
    assert "proxy_set_header Authorization $auth_authorization_" in location
    assert "ssl_verify_client optional;" in server


def test_auth_edge_rejects_unauthenticated_and_wrong_issuer(host):
    result, _ = _auth_request(host)
    assert result.rc == 0
    assert result.stdout.strip() == "401"

    result, _ = _auth_request(
        host,
        (
            "--cert",
            "/tmp/reverse-proxy-auth/pki/wrong-client-fullchain.crt",
            "--key",
            "/tmp/reverse-proxy-auth/pki/wrong-client.key",
        ),
    )
    assert result.rc == 0
    assert result.stdout.strip() == "403"


def test_auth_valid_certificate_translates_identity_in_any_rdn_order(host):
    for certificate in ("valid-client", "valid-client-rdn-first"):
        result, body = _auth_request(
            host,
            (
                "--cert",
                "/tmp/reverse-proxy-auth/pki/%s-fullchain.crt" % certificate,
                "--key",
                "/tmp/reverse-proxy-auth/pki/%s.key" % certificate,
                "-H",
                "X-Remote-User: admin",
                "-H",
                "X-Remote-Group: admins",
                "-H",
                "X-Remote-Extra-Foo: spoof",
                "-H",
                "Authorization: Bearer spoof",
            ),
        )
        assert result.rc == 0
        assert result.stdout.strip() == "200"
        assert (
            "user=kubeclusteradm|group=system:masters|extra=|authorization="
            in body
        )


def test_auth_bearer_passthrough_strips_spoofed_remote_headers(host):
    for header in (
        "Authorization: Bearer test-token",
        "Authorization: bearer test-token",
    ):
        result, body = _auth_request(
            host,
            (
                "-H",
                header,
                "-H",
                "X-Remote-User: admin",
                "-H",
                "X-Remote-Group: admins",
                "-H",
                "X-Remote-Extra-Foo: spoof",
            ),
        )
        assert result.rc == 0
        assert result.stdout.strip() == "200"
        expected_auth = header.split(": ", 1)[1]
        assert body.strip() == (
            "user=|group=|extra=|authorization=%s" % expected_auth
        )

    empty_bearer, _ = _auth_request(
        host,
        ("-H", "Authorization: Bearer   "),
    )
    assert empty_bearer.rc == 0
    assert empty_bearer.stdout.strip() == "401"


def test_static_upstream_client_certificate_is_staged_and_rendered(host):
    cert = host.file(
        "/usr/share/dockerdata/nginx/pki/"
        f"auth.{DOMAIN}-upstream-client.crt"
    )
    key = host.file(
        "/usr/share/dockerdata/nginx/pki/"
        f"auth.{DOMAIN}-upstream-client.key"
    )
    with host.sudo():
        location = host.file(
            f"/usr/share/dockerdata/nginx/vhost.d/auth.{DOMAIN}_location"
        ).content.decode()
        cert_mode = host.run("stat -c '%%a' %s" % cert.path).stdout.strip()
        key_mode = host.run("stat -c '%%a' %s" % key.path).stdout.strip()
    assert cert.exists
    assert key.exists
    assert cert_mode == "644"
    assert key_mode == "600"
    assert (
        "proxy_ssl_certificate /etc/nginx/certs/"
        f"auth.{DOMAIN}-upstream-client.crt;" in location
    )
    assert (
        "proxy_ssl_certificate_key /etc/nginx/certs/"
        f"auth.{DOMAIN}-upstream-client.key;" in location
    )


def test_ipa_certificate_tasks_use_service_keytab_and_isolated_cas():
    import os

    role_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..")
    )
    cert_task = os.path.join(role_root, "tasks", "ipa-certificate.yml")
    certs_task = os.path.join(role_root, "tasks", "ipa-certificates.yml")
    with open(cert_task, encoding="utf-8") as stream:
        cert_body = stream.read()
    with open(certs_task, encoding="utf-8") as stream:
        certs_body = stream.read()
    assert "principal: admin" not in cert_body
    assert "mode: '0755'\n  become: true\n  when: ipa_keytab" not in cert_body
    assert "ansible.builtin.tempfile:" in cert_body
    assert "/tmp/{{" not in certs_body
    assert "ipa_frontend_ca | default(reverse_proxy_ipa_ca_name)" in certs_body
