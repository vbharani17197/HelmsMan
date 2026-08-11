# Hosting Helmsman on a single AWS EC2 instance

This is the simplest way to run the platform on AWS: one Ubuntu EC2 instance
running the same `docker compose up` you'd run locally. No ECS, EKS, RDS, or
load balancer involved.

Two ways through it: the **Console** path (click through the AWS web console) or
the **CLI** path (copy-paste commands). Pick one. The CLI path is faster if you
already have the AWS CLI configured.

> Cost note: a `t3.small` runs roughly $15/month on-demand if left on 24/7,
> plus a little for the EBS disk. Stop the instance when you're not using it to
> avoid the compute charge.

---

## 0. What you need

- An AWS account with permission to create EC2 instances and security groups.
- An SSH key pair (you can create one during the steps below).
- The project zip (`ai-native-devops-platform.zip`) — you'll copy it to the
  instance, or clone it from your own Git remote.

Recommended instance size: **t3.small** (2 GB RAM). The build compiles a React
app and Python deps; t3.micro (1 GB) can run out of memory during the build.

---

## Path A — AWS Console (point and click)

### A1. Launch the instance
1. EC2 console → **Launch instances**.
2. **Name**: `helmsman`.
3. **AMI**: Ubuntu Server 24.04 LTS (64-bit x86).
4. **Instance type**: `t3.small`.
5. **Key pair**: create a new one (e.g. `helmsman-key`), download the `.pem`,
   keep it safe. You'll need it to SSH in.
6. **Network settings** → Edit → create a security group with these inbound rules:
   - SSH — TCP **22** — Source: **My IP** (not 0.0.0.0/0).
   - Custom TCP — TCP **8080** — Source: **My IP** (the app UI). Open it wider
     only when you understand the exposure; see the security note at the end.
7. **Storage**: bump the root volume to **20 GB** (Docker images add up).
8. **Launch instance**, then open the instance and copy its **Public IPv4 address**.

### A2. Connect
On your machine:
```bash
chmod 400 helmsman-key.pem
ssh -i helmsman-key.pem ubuntu@<PUBLIC_IP>
```

Now continue at **"Install Docker and run"** below — both paths converge there.

---

## Path B — AWS CLI

Run these locally with the AWS CLI configured (`aws configure`). Adjust the
region as needed; this uses your default VPC.

```bash
# B1. Pick a region and find the latest Ubuntu 24.04 AMI
export AWS_REGION=us-east-1
AMI=$(aws ssm get-parameters \
  --names /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query 'Parameters[0].Value' --output text)
echo "AMI=$AMI"

# B2. Create a key pair (saves a .pem locally)
aws ec2 create-key-pair --key-name helmsman-key \
  --query 'KeyMaterial' --output text > helmsman-key.pem
chmod 400 helmsman-key.pem

# B3. Create a security group in your default VPC
SG=$(aws ec2 create-security-group --group-name helmsman-sg \
  --description "Helmsman platform" --query 'GroupId' --output text)
echo "SG=$SG"

# B4. Allow SSH (22) and the app (8080) from YOUR IP only
MYIP=$(curl -s https://checkip.amazonaws.com)
aws ec2 authorize-security-group-ingress --group-id $SG \
  --protocol tcp --port 22 --cidr ${MYIP}/32
aws ec2 authorize-security-group-ingress --group-id $SG \
  --protocol tcp --port 8080 --cidr ${MYIP}/32

# B5. Launch the instance with a 20 GB disk
IID=$(aws ec2 run-instances --image-id $AMI --instance-type t3.small \
  --key-name helmsman-key --security-group-ids $SG \
  --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeSize":20}}]' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=helmsman}]' \
  --query 'Instances[0].InstanceId' --output text)
echo "Instance=$IID"

# B6. Wait, then get the public IP
aws ec2 wait instance-running --instance-ids $IID
IP=$(aws ec2 describe-instances --instance-ids $IID \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
echo "Public IP: $IP"

# B7. Connect
ssh -i helmsman-key.pem ubuntu@$IP
```

---

## Install Docker and run (both paths converge here)

You're now SSH'd into the instance as `ubuntu`.

```bash
# 1. Install Docker Engine + compose plugin (official convenience script)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu

# 2. Re-apply the group so you can run docker without sudo
exit                       # log out
# ...then SSH back in:
ssh -i helmsman-key.pem ubuntu@<PUBLIC_IP>
docker run --rm hello-world   # sanity check: should print "Hello from Docker!"
```

### Get the code onto the instance

**Option 1 — copy the zip from your machine** (run locally, not on the instance):
```bash
scp -i helmsman-key.pem ai-native-devops-platform.zip ubuntu@<PUBLIC_IP>:~/
```
Then on the instance:
```bash
sudo apt-get update && sudo apt-get install -y unzip
unzip ai-native-devops-platform.zip
cd ai-devops
```

**Option 2 — clone from your own Git remote** (if you pushed it somewhere):
```bash
git clone <your-repo-url> ai-devops
cd ai-devops
```

### Configure and start
```bash
cp .env.example .env
# Generate a real secret key and drop it in:
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" .env
# Edit .env to add repo tokens / webhook secret only if you need them:
nano .env

# Build and start in the background
docker compose up --build -d
```

First build takes a few minutes (it compiles the frontend and installs the
backend image with the docker CLI, kubectl, and terraform). Watch progress with:
```bash
docker compose logs -f
```

### Open the UI
In your browser:
```
http://<PUBLIC_IP>:8080
```

You should see the Helmsman control plane. Add a public GitHub repo to confirm
analysis works end to end.

---

## Day-2 operations

```bash
docker compose ps             # service status
docker compose logs -f backend
docker compose restart backend
docker compose down           # stop everything (data volume persists)
docker compose up -d --build  # update after pulling new code
```

The SQLite database and cloned workspaces live in the `platform_data` Docker
volume, so they survive `docker compose down` and instance reboots. They are
**not** backed up automatically — see below.

### Auto-start on reboot
Compose services use `restart: unless-stopped`, so they come back after a
reboot **as long as the Docker daemon starts on boot** (the get.docker.com
script enables that by default). Verify with `sudo systemctl is-enabled docker`.

### Backups (optional but recommended)
Snapshot the data volume periodically:
```bash
docker run --rm -v ai-devops_platform_data:/data -v $PWD:/backup alpine \
  tar czf /backup/helmsman-data-$(date +%F).tar.gz -C /data .
```
Copy the resulting tarball to S3 if you want off-instance backups.

### Saving money
Stop the instance when idle — you keep the disk (and your data) but stop paying
for compute:
```bash
aws ec2 stop-instances --instance-ids <INSTANCE_ID>
aws ec2 start-instances --instance-ids <INSTANCE_ID>   # note: public IP changes on restart
```
If the changing IP is annoying, allocate an Elastic IP and associate it with the
instance (free while associated with a running instance).

---

## Security notes — read before exposing this

This platform mounts the host Docker socket and builds/runs arbitrary
repositories. **Treat the instance as having root-equivalent trust.** Some
practical guardrails:

- **Keep the security group locked to your IP.** Port 8080 has no
  authentication in front of it. Anyone who can reach it can deploy code on your
  instance. Do not open 8080 to `0.0.0.0/0`.
- If you need remote access from changing locations, prefer an **SSH tunnel**
  over opening 8080 publicly:
  ```bash
  ssh -i helmsman-key.pem -L 8080:localhost:8080 ubuntu@<PUBLIC_IP>
  # then browse to http://localhost:8080 on your own machine
  ```
- If you must expose it to others, put it behind something that adds TLS **and**
  authentication (e.g. a reverse proxy with basic auth, an ALB + Cognito, or a
  VPN). That's beyond this single-instance guide.
- Only point Helmsman at repositories you trust. The allow-list in `.env`
  (`ALLOWED_REPO_HOSTS`) restricts which Git hosts it will clone from.
- Rotate the `.pem` and any tokens in `.env` if they're ever exposed.

---

## Troubleshooting

- **Build killed / out of memory**: you're probably on t3.micro. Resize to
  t3.small (stop instance → Actions → Instance settings → Change instance type).
- **Can't reach :8080**: check the security group has your *current* IP (it
  changes), and that `docker compose ps` shows `frontend` running.
- **`docker: permission denied`**: you didn't log out/in after `usermod -aG
  docker`. Reconnect via SSH.
- **`http://...:8080` loads but API calls fail**: check `docker compose logs
  backend`; the frontend proxies `/api` to the backend container over the
  compose network, so the backend must be healthy.
