"""Generate explicit HTTPS virtual hosts; output contains a private proxy key."""
import argparse, ipaddress, json, os, re, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from console import LABEL

def render(domain,key,certificate,certificate_key,services,console_port=8090,listen='443 ssl',email_gateway_key='',foxel_gateway_key='',foxel_gateway_host='',mcsm_gateway_key='',mcsm_gateway_host='',mcsm_socket_enabled=False,mcsm_files_enabled=False,strict_direct_access=False,certificates=None):
    if not all(LABEL.fullmatch(x) for x in domain.split('.')) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',key) or not 1<=console_port<=65535:raise ValueError('Invalid domain, key or port')
    def safe_pair(pair):
        if not isinstance(pair,(list,tuple)) or len(pair)!=2 or any(not isinstance(p,str) or not re.fullmatch(r'/[A-Za-z0-9_./-]+',p) for p in pair):raise ValueError('Use an absolute safe Linux certificate and key path')
        return pair
    safe_pair((certificate,certificate_key))
    if email_gateway_key and (not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',email_gateway_key) or email_gateway_key==key or 'email.'+domain not in services):raise ValueError('Email gateway requires a separate secret and configured email host')
    if foxel_gateway_key or foxel_gateway_host:
        if not foxel_gateway_key or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',foxel_gateway_key) or foxel_gateway_key in (key,email_gateway_key) or not foxel_gateway_host or foxel_gateway_host=='email.'+domain or foxel_gateway_host not in services:raise ValueError('Foxel gateway requires an explicit separate host and secret')
    if mcsm_gateway_key or mcsm_gateway_host:
        if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',mcsm_gateway_key) or mcsm_gateway_key in (key,email_gateway_key,foxel_gateway_key) or not mcsm_gateway_host or mcsm_gateway_host in ('email.'+domain,foxel_gateway_host) or mcsm_gateway_host not in services:raise ValueError('MCSManager gateway requires an explicit separate host and secret')
    if (mcsm_socket_enabled or mcsm_files_enabled) and not mcsm_gateway_key:raise ValueError('Managed data channels require MCSManager gateway configuration')
    central='console.'+domain
    hosts=[]
    for host,upstream in services.items():
        suffix='.'+domain
        if host==central or not host.endswith(suffix) or not LABEL.fullmatch(host[:-len(suffix)]):raise ValueError('Invalid service hostname: '+host)
        ip,sep,port=upstream.rpartition(':');addr=ipaddress.IPv4Address(ip)
        if not sep or not (addr.is_loopback or addr in ipaddress.IPv4Network('10.0.0.0/8') or addr in ipaddress.IPv4Network('172.16.0.0/12') or addr in ipaddress.IPv4Network('192.168.0.0/16')) or not 1<=int(port)<=65535:raise ValueError('Use loopback or RFC1918 IPv4 upstream:port')
        hosts.append((host,upstream))
    if certificates is not None:
        if not isinstance(certificates,dict) or set(certificates)!={central,*services}:raise ValueError('Certificates must cover exactly the central and configured service hosts')
        for pair in certificates.values():safe_pair(pair)
    def tls_for(host):
        cert,priv=safe_pair(certificates[host] if certificates is not None else (certificate,certificate_key))
        return f'''listen {listen};
    ssl_certificate {cert};
    ssl_certificate_key {priv};
    ssl_protocols TLSv1.2 TLSv1.3;
    add_header Strict-Transport-Security "max-age=31536000" always;'''
    proxy=f'''proxy_pass http://127.0.0.1:{console_port};
        proxy_set_header Host $host;
        proxy_set_header X-Skyski-Proxy-Key "{key}";
        proxy_set_header X-Skyski-Client $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;'''
    # Each expression removes the gateway cookie from the upstream Cookie header.
    # Rejecting duplicate same-name cookies is handled by host-only browser semantics.
    out=r'''# Generated for inclusion within nginx's http context. Keep this file private.
map $http_upgrade $skyski_connection_upgrade { default upgrade; '' close; }
map $http_cookie $skyski_app_cookie {
    "~^__Host-skyski_service=[^;]*;\s*(?<sk_after>.*)$" $sk_after;
    "~^(?<sk_before>.*);\s*__Host-skyski_service=[^;]*(?<sk_tail>;.*)$" $sk_before$sk_tail;
    "~^(?<sk_prefix>.*);\s*__Host-skyski_service=[^;]*$" $sk_prefix;
    "~^__Host-skyski_service=[^;]*$" "";
    default $http_cookie;
}
'''
    out+=f'''server {{
    {tls_for(central)}
    server_name {central};
    # Do not log query strings containing one-time state or grant values.
    access_log off;
    location /internal/ {{ return 404; }}
    location /_skyski/ {{ return 404; }}
    location / {{
        {proxy}
    }}
}}
'''
    for host,upstream in hosts:
        email_proof=email_gateway_key if host=='email.'+domain else ''
        foxel_proof=foxel_gateway_key if host==foxel_gateway_host else ''
        mcsm_proof=mcsm_gateway_key if host==mcsm_gateway_host else ''
        subject_header='$skyski_subject' if email_proof or foxel_proof or mcsm_proof else ''
        session_header='$skyski_session' if mcsm_proof else ''
        lease_header='$skyski_mcsm_lease' if mcsm_proof else ''
        file_stream='proxy_request_buffering off;' if mcsm_proof and mcsm_files_enabled else ''
        private_log='access_log off;' if mcsm_proof else ''
        # auth_request inherits the original Content-Length before proxying.
        # Match the chunk limit here as well; the auth upstream still receives no body.
        auth_body_limit='client_max_body_size 3m;' if mcsm_proof and mcsm_files_enabled else ''
        socket_guard='location = /socket.io { return 403; } location ^~ /socket.io/ { return 403; }' if mcsm_proof and not mcsm_socket_enabled else ''
        denial='error_page 401 403 500 502 503 504 = @skyski_denied;' if strict_direct_access else 'error_page 401 = @skyski_login;'
        entry_locations=f'''location = /_skyski/provision/prepare {{
        client_max_body_size 4k;
        access_log off;
        proxy_intercept_errors on;
        error_page 401 403 404 405 429 = @skyski_denied;
        {proxy}
    }}
    location = /_skyski/provision/redeem {{
        client_max_body_size 4k;
        access_log off;
        proxy_intercept_errors on;
        error_page 401 403 404 405 429 = @skyski_denied;
        {proxy}
    }}
    location /_skyski/ {{ return 444; }}
    location @skyski_denied {{ return 444; }}''' if strict_direct_access else f'''location = /_skyski/start {{ access_log off; {proxy} }}
    location = /_skyski/callback {{ access_log off; {proxy} }}
    location /_skyski/ {{ return 404; }}
    location @skyski_login {{ return 302 https://{host}/_skyski/start; }}'''
        if strict_direct_access and socket_guard:socket_guard=socket_guard.replace('return 403','return 444')
        service_proxy=f'''        auth_request /_skyski/check;
        auth_request_set $skyski_subject $upstream_http_x_skyski_subject;
        auth_request_set $skyski_session $upstream_http_x_skyski_session;
        auth_request_set $skyski_mcsm_lease $upstream_http_x_skyski_mcsm_lease;
        {denial}
        proxy_intercept_errors off;
        proxy_pass http://{upstream};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Skyski-Proxy-Key "";
        proxy_set_header X-Skyski-Client "";
        proxy_set_header X-Skyski-Request "";
        proxy_set_header X-Skyski-Email-Gateway "{email_proof}";
        proxy_hide_header X-Skyski-Email-Gateway;
        proxy_set_header X-Skyski-Foxel-Gateway "{foxel_proof}";
        proxy_hide_header X-Skyski-Foxel-Gateway;
        proxy_set_header X-Skyski-Mcsm-Gateway "{mcsm_proof}";
        proxy_hide_header X-Skyski-Mcsm-Gateway;
        proxy_set_header X-Skyski-Session "{session_header}";
        proxy_hide_header X-Skyski-Session;
        proxy_set_header X-Skyski-Mcsm-Lease "{lease_header}";
        proxy_hide_header X-Skyski-Mcsm-Lease;
        proxy_set_header X-Skyski-Subject "{subject_header}";
        proxy_hide_header X-Skyski-Subject;
        proxy_set_header X-Forwarded-User "";
        proxy_set_header X-Remote-User "";
        proxy_set_header Cookie $skyski_app_cookie;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $skyski_connection_upgrade;
        proxy_buffering off;
        {file_stream}
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;'''
        # Only the chunk endpoint needs more than nginx's default 1 MiB body.
        # Match the panel's hard 3 MiB bound, including multipart overhead.
        chunk_location=f'''location ^~ /upload-piece/ {{
        client_max_body_size 3m;
{service_proxy}
    }}''' if mcsm_proof and mcsm_files_enabled else ''
        out+=f'''server {{
    {tls_for(host)}
    server_name {host};
    location = /_skyski/check {{
        internal;
        {auth_body_limit}
        proxy_pass http://127.0.0.1:{console_port}/internal/check;
        proxy_set_header Host $host;
        proxy_set_header X-Skyski-Proxy-Key "{key}";
        proxy_set_header X-Skyski-Client $remote_addr;
        proxy_pass_request_body off;
        proxy_set_header Content-Length "";
        access_log off;
    }}
    {entry_locations}
    location = /internal/mcsm/revalidate {{ return {444 if strict_direct_access else 404}; }}
    {socket_guard}
    {private_log}
    location / {{
{service_proxy}
    }}
    {chunk_location}
}}
'''
    return out

def main():
    p=argparse.ArgumentParser();p.add_argument('--services',required=True,help='JSON file mapping explicit host to private IPv4:port');p.add_argument('--cert',required=True);p.add_argument('--cert-key',required=True);p.add_argument('--certificates',help='JSON mapping each exact host to [certificate PEM, private key PEM]');p.add_argument('--output',required=True);p.add_argument('--console-port',type=int,default=8090);args=p.parse_args()
    text=render(os.getenv('CONSOLE_DOMAIN','skyski.top'),os.environ.get('CONSOLE_PROXY_KEY',''),args.cert,args.cert_key,json.loads(Path(args.services).read_text()),args.console_port,email_gateway_key=os.getenv('SKYSKI_EMAIL_GATEWAY_KEY',''),foxel_gateway_key=os.getenv('SKYSKI_FOXEL_GATEWAY_KEY',''),foxel_gateway_host=os.getenv('SKYSKI_FOXEL_GATEWAY_HOST',''),mcsm_gateway_key=os.getenv('SKYSKI_MCSM_GATEWAY_KEY',''),mcsm_gateway_host=os.getenv('SKYSKI_MCSM_GATEWAY_HOST',''),mcsm_socket_enabled=os.getenv('SKYSKI_MCSM_SOCKET_ENABLED')=='1',mcsm_files_enabled=os.getenv('SKYSKI_MCSM_FILES_ENABLED')=='1',strict_direct_access=os.getenv('SKYSKI_STRICT_DIRECT_ACCESS')=='1',certificates=json.loads(Path(args.certificates).read_text()) if args.certificates else None)
    path=Path(args.output)
    # Refuse overwrite so an active configuration cannot be silently replaced.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(text)
    print('Created private configuration:',path)
if __name__=='__main__':main()
