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

Create a root `.env` file (it is ignored by Git) and set:

```dotenv
POSTGRES_PASSWORD=replace-with-a-strong-database-password
SECRET_KEY=replace-with-a-long-random-session-secret
SESSION_COOKIE_SECURE=false
```

Uploads use the backend's local `uploads` directory. No AWS account, SDK, credentials, or IAM role is needed for local development.

### Local setup

From the repository root, start PostgreSQL, build the backend, and apply the additive migration:

```powershell
docker compose up -d db
docker compose build backend
docker compose run --rm backend flask --app app db upgrade
```

The Compose frontend is available at `http://localhost:8080`. When using the PowerShell launchers, Angular is available at `http://localhost:4200`. The backend stores files under `backend/uploads/students/{student_id}/`; Compose bind-mounts this directory so uploads survive backend container replacement.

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

### AWS deployment reference

The local upload implementation does not call AWS. These existing deployment notes are retained for later production work; they are not required for local startup.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::REPLACE_WITH_BUCKET_NAME/students/*"
    }
  ]
}
```

The GitHub OIDC/SSM deployment configuration is unchanged.

The GitHub SSM deployment applies migrations after bringing up the existing database service and before restarting application services. The additive migration ensures the three file key columns exist on existing student rows and copies any current keys from `student_files`; that table remains in place for file metadata and compatibility. Existing student rows and PostgreSQL volumes are preserved.
