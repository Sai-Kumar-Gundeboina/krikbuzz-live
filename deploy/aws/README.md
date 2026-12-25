# AWS deployment (Hyderabad)

The selected architecture uses AWS Amplify Hosting for the React application, an EC2 instance in `ap-south-2` for FastAPI, Docker's persistent volume for SQLite, and a CloudFront distribution for the API's public HTTPS and WSS hostname. The browser connects directly to the API origin over TLS. CloudFront forwards the authorization, query string and WebSocket handshake headers to EC2 and disables API caching.

The supplied CloudFormation templates create resources that may incur AWS charges. They require an AWS account, region-specific VPC/subnet, key pair, SSH source IP and the CloudFront-managed prefix list ID. The templates are prepared for deployment and should be validated with CloudFormation before creation.

## 1. Create the backend instance

Choose Hyderabad (`ap-south-2`) and a public subnet in your VPC. Create or select an EC2 key pair for SSH access. Retrieve the CloudFront prefix list ID using AWS CloudShell or an authenticated AWS CLI:

```bash
aws ec2 describe-managed-prefix-lists \
  --region ap-south-2 \
  --filters Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing \
  --query 'PrefixLists[0].PrefixListId' --output text
```

Create a CloudFormation stack named `krikbuzz-live-ec2`, uploading `ec2.yml` and providing the selected VPC, subnet, key pair, your public IPv4 address with `/32`, and prefix list ID. The instance user data installs and enables Docker. The security group restricts port 8000 to the CloudFront origin-facing prefix list.

Record `PublicDnsName` from the stack outputs. Keep the instance and its encrypted EBS root volume running for the duration of the hackathon. The instance's public DNS can change after a stop/start, so update the CloudFront origin if that happens.

## 2. Upload and start FastAPI

Create an archive from the committed backend source on your workstation. The private `.env` and local SQLite database are excluded from this archive.

```powershell
New-Item -ItemType Directory -Path deploy/aws/out -Force | Out-Null
git archive --format=zip --output=deploy/aws/out/backend.zip HEAD backend
scp -i <key.pem> deploy/aws/out/backend.zip ec2-user@<EC2_DNS>:/opt/krikbuzz-live/
scp -i <key.pem> .env ec2-user@<EC2_DNS>:/opt/krikbuzz-live/.env
```

Connect to the instance and start the backend container:

```bash
cd /opt/krikbuzz-live
chmod 600 .env
unzip -o backend.zip
docker build -t krikbuzz-backend backend
docker volume create krikbuzz-data
docker run -d --name krikbuzz-live --restart unless-stopped \
  --env-file .env -e DATABASE_PATH=/app/data/krikbuzz.sqlite3 \
  -p 8000:8000 -v krikbuzz-data:/app/data krikbuzz-backend
curl http://127.0.0.1:8000/api/health
```

The Docker volume retains users, balls, predictions, chat and generated commentary across container restarts. Keep the `.env` server-side. When updating the container, reuse the volume and the same environment settings. Configure an explicit `JWT_SECRET` or allow the database to persist the generated secret.

## 3. Create the secure public API endpoint

Create the CloudFormation stack `krikbuzz-live-cloudfront` from `cloudfront.yml`, setting `OriginDomain` to the EC2 `PublicDnsName`. The distribution uses its default AWS HTTPS certificate and forwards all viewer headers and query strings. The EC2 origin connection is HTTP on port 8000 restricted to CloudFront. If you have a domain and a trusted origin certificate, configure HTTPS between CloudFront and EC2 as well.

Wait for the distribution to be deployed and copy its `BackendUrl` output. Confirm `https://<distribution>.cloudfront.net/api/health` returns `{"status":"ok"}` and test `wss://<distribution>.cloudfront.net/ws?matchId=demo&since=0`.

Official AWS references: [CloudFront WebSockets](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/distribution-working-with.websockets.html), [managed origin request policies](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-managed-origin-request-policies.html), [CloudFront prefix lists](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/LocationsOfEdgeServers.html).

## 4. Publish React on Amplify Hosting

Build a separate static deployment archive with the public backend address. This preserves the local frontend build.

```powershell
.\deploy\aws\package-frontend.ps1 -ApiUrl 'https://<distribution>.cloudfront.net'
```

In Amplify Hosting, select **Create new app**, choose **Deploy without Git**, create the app `krikbuzz-live` with branch `main`, then upload `deploy/aws/out/amplify.zip`. Alternatively, connect a private Git repository using root `amplify.yml` and set the `VITE_API_URL` environment variable to the CloudFront URL.

Copy the Amplify-provided HTTPS hostname. On EC2, edit only the `FRONTEND_ORIGINS` line in `/opt/krikbuzz-live/.env` to include that origin, then recreate the backend container with the same `krikbuzz-data` volume so that the changed environment takes effect.

Official reference: [Amplify manual deployment](https://docs.aws.amazon.com/amplify/hosting/userguide/manual-deploys.html).

## 5. Verify the public link

- Open the Amplify site and check the WebSocket connection status.
- Check continuous ball delivery and scoreboard changes in two browser sessions.
- Create a fan account and test prediction, chat and grounded Q&A.
- Disconnect a client, reconnect with its previous sequence, and verify replay.
- Run the 50-client fan-out and replay check against the public endpoint before submitting:

```powershell
.\.venv\Scripts\python.exe -m backend.tests.load_ws --url 'https://<distribution>.cloudfront.net'
```
