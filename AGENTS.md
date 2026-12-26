# Overview

The purpose of this workspace is to collect different tools that will be useful for the `Networking Agent`. The `Networking Agent` is the name I have given to a project where you type in your job search parameters, and it will give you a list of companies to look at, people to connect with, and jobs to apply to.

# Drive

Sometimes, the developer writes notes for features / changes into the `NetworkingAgent` Google Drive folder.

# Railway App

The project is called "observant-learning" in Railway. Push to the `main` branch to automatically deploy the app.

Data is stored in a separate volume at `data/` so that data isn't lost on redeploys.

# Using the TODO

After you complete a task from the `TODO.md` check of the box.

# Version-Control

Always benchmark your work by making committing meaningful, working changes (don't save something that's broken).

Use the `Conventional Commits` format for saving work.

# Pre-commit Hooks

Every commit runs Ruff (lint and format), ty (types) and Complexipy (cognitive complexity, limit 15) on `backend/`. The config is `.pre-commit-config.yaml`.

- Set up once per clone, from `backend/` with the `.venv` active: `pip install -r requirements-dev.txt`, then `pre-commit install`.
- Check everything without committing: `pre-commit run --all-files`.
- If a hook fails, fix the code and commit again (Ruff may have fixed files already: stage them). Never skip the hooks with `--no-verify`, and don't raise the complexity limit: split the function instead.

# Folder Structure

The app lives at the repo root: `backend/` (FastAPI), `frontend/` (Vite + React), `research/` (scripts, not used at runtime), `docs/`, and the `Dockerfile`.

Use a `Service Oriented` folder structure to group files in the `backend`.

# Anti-Patterns

Here are some coding patterns that must be strictly avoided, along with their solutions.

*God Modules*: Grouping thousands of lines of code into a single file -> break large files into seperate, clearly defined files.

# Documentation

For any large change you are going to make, write up the plan for that change into `docs/` so that there is auditability of the development process.