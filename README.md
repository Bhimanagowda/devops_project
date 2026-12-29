Project development and DevOps phases
1. Phase 1 – Local application development
   Foundation
   - Install Python, Angular and PostgreSQL
   - Create Flask backend
   - Connect PostgreSQL
   - Implement all CRUD APIs
   - Develop Angular UI
   - Test using Postman
   Deliverable: Fully working local application.
2. Phase 2 – Linux and networking
   - Install Ubuntu (using WSL2 on Windows)
   - Learn Linux commands
   - Understand file permissions
   - Configure SSH
   - Understand IP, DNS, ports and HTTP
   - Run the application on Linux
   Deliverable: Application running on Ubuntu.
3. Phase 3 – Git and GitHub
   - Initialize Git
   - Create GitHub repository
   - Create feature branches
   - Push frontend and backend
   - Create pull requests
   - Resolve merge conflicts
   Deliverable: Complete project stored in GitHub.
4. Phase 4 – Bash and automation
   - Write Bash scripts
   - Automate backend startup
   - Automate frontend build
   - Automate database backup
   - Write health-check scripts
   Deliverable: Automated development workflow.
5. Phase 5 – Docker and Docker Compose
   - Create backend Dockerfile
   - Create frontend Dockerfile
   - Configure PostgreSQL container
   - Create docker-compose.yaml
   - Configure volumes and networks
   - Dockerize the complete application
   Deliverable: Run all three services using one command.
6. Phase 6 – CI/CD with GitHub Actions
   - Understand CI and CD
   - Configure automated testing
   - Run Angular build
   - Run Python backend tests
   - Build Docker images
   - Push images to container registry
   - Configure deployment workflow
   Deliverable: Automated build and deployment pipeline.
7. Phase 7 – AWS Cloud + Terraform + Ansible
   - Create AWS account and understand billing
   - Learn IAM, VPC and EC2
   - Configure security groups
   - Provision infrastructure using Terraform
   - Configure servers using Ansible
   - Deploy application to AWS
   Deliverable: Application accessible through a public URL.
8. Phase 8 – Kubernetes
   - Understand Kubernetes architecture
   - Create a local cluster using Minikube
   - Create Deployment YAML
   - Create Service YAML
   - Configure ConfigMaps and Secrets
   - Configure persistent storage for PostgreSQL
   - Perform scaling and rolling updates
   Deliverable: Application running inside Kubernetes.
9. Phase 9 – Nginx, security and reliability
   - Configure Nginx reverse proxy
   - Configure HTTPS and TLS
   - Understand firewall rules
   - Secure application secrets
   - Configure database backups
   - Learn recovery and rollback
   Deliverable: More production-ready application.
10. Phase 10 – Monitoring and logging
    - Install Prometheus
    - Configure Grafana dashboards
    - Monitor CPU and memory
    - Monitor API health
    - Configure alerts
    - Understand application logs
    Deliverable: Monitor the complete application.

## Student files and local setup

### Environment configuration

Set these values in the root `.env` used by Docker Compose. Keep AWS access keys out of `.env`:

```dotenv
POSTGRES_PASSWORD=replace-with-a-strong-database-password
SECRET_KEY=replace-with-a-long-random-session-secret
SESSION_COOKIE_SECURE=false
AWS_S3_BUCKET=northstar-student-files-2026
AWS_REGION=ap-south-2
# Set true only after legacy local uploads are copied to S3 and verified.
S3_PREFER_REMOTE=false
```

The backend uses boto3's default credential provider chain. On EC2 it uses the instance role. For local Docker Compose development, the project `.aws` directory is mounted read-only at `/root/.aws`; point `AWS_CONFIG_DIR` at your existing AWS config directory and set `AWS_PROFILE` before starting Compose when using a named profile. Direct PowerShell backend startup reads the profile from the normal AWS config location. No credentials are stored by this project.

The existing `backend/uploads` bind mount remains in place so legacy uploads are retained during the S3 transition. New uploads go directly to the private S3 bucket.

### Local setup

For a new local database, start PostgreSQL, build the backend, and apply the existing migrations:

```powershell
docker compose up -d db
docker compose build backend
docker compose run --rm backend flask --app app db upgrade
```

The Compose frontend is available at `http://localhost:8080`. When using the PowerShell launchers, Angular is available at `http://localhost:4200`. Local uploads require an AWS profile with access to the configured bucket; use a non-production bucket for development when possible.

For direct local startup, run the existing PowerShell launchers from the repository root:

```powershell
.\scripts\start-backend.ps1
.\scripts\start-frontend.ps1
```

```powershell
docker compose up -d --build
```

Run backend tests from the repository root with a temporary SQLite database:

```powershell
$env:DATABASE_URL = 'sqlite:///:memory:'
python -m unittest discover -s backend/tests -v
```

Run Angular tests and a production build:

```powershell
Set-Location frontend
npm ci
npx ng test --watch=false
npm run build
```

### EC2 deployment

The backend uses the EC2 instance role and reads `AWS_S3_BUCKET` and `AWS_REGION` from Compose. This integration needs no database migration. For a manual deployment from the existing EC2 checkout:

1. Confirm the root `.env` has the bucket and region values and does not contain AWS keys. Do not replace the file.
2. Confirm the instance role is active with `aws sts get-caller-identity` and can access `northstar-student-files-2026`. If IMDSv2 is required, verify the instance metadata response hop limit is `2` so the backend container can receive role credentials ([AWS metadata options](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-options.html)).
3. Back up PostgreSQL and the current `backend/uploads` directory before changing the running application.
4. Run `docker compose build backend frontend` and `docker compose up -d --build`. Do not run migrations for this S3 change.
5. Check `docker compose ps` and `docker compose logs --tail=100 backend`, then verify admin login, file upload, display, playback, replacement, and deletion.

The GitHub deployment remains separate. This change removes the automatic migration command from its SSM deployment command; it does not alter the database or deploy from Codex.

### Safe migration of existing local uploads

Existing database object keys can be reused as S3 keys; no student row update is needed. Keep `S3_PREFER_REMOTE=false` until migration verification passes. On EC2, use a maintenance window to pause uploads, back up PostgreSQL and `backend/uploads`, then copy the legacy directory without a delete option:

```bash
aws s3 sync /home/ubuntu/devops_project/backend/uploads/students \
  s3://northstar-student-files-2026/students
```

Compare local and S3 object counts, sizes, and SHA-256 hashes for every existing file. Keep the local directory and backups intact until all comparisons pass and an admin has confirmed profile images, marks cards, and videos load from S3. Then set `S3_PREFER_REMOTE=true` in the existing root `.env` and restart only the backend with `docker compose up -d --no-deps backend`. The local files remain available as a backup; remove them only as a separately reviewed cleanup after the S3 copy has been in production and verified.
