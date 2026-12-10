# Installation

You need these free tools on your computer. The commands are for Windows PowerShell, with Mac and
Linux equivalents where they differ.

| Tool | Version | Check |
| --- | --- | --- |
| Git | any recent | `git --version` |
| Python | 3.12 | `py -3.12 --version` (Mac/Linux: `python3.12 --version`) |
| Node.js | 22 LTS | `node --version` |
| A PostgreSQL 16 database | 16 | a free Supabase project, or PostgreSQL installed locally |

1. **Get the code.**
   - From your private GitHub repository:
     ```powershell
     git clone https://github.com/YOUR-NAME/YOUR-REPO.git estara
     cd estara
     ```
   - From the bundle:
     ```powershell
     git clone estara.bundle estara
     cd estara
     ```
2. **Install the API's packages.** This creates a virtual environment in `backend\.venv`.
   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -e ".[dev]"
   cd ..
   ```
   If PowerShell refuses to run `Activate.ps1`, run this once, then try again:
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
3. **Install the website's packages.**
   ```powershell
   cd frontend
   npm ci
   cd ..
   ```

Next: [local-development.md](local-development.md).
