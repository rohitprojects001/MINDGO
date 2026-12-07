# MINDGO — Project Information for College Submission

## Project title
MINDGO: AI-Powered Personal Operating System

## Problem statement
People keep useful information in separate documents, notes, projects and task lists. Finding the right information and turning it into action takes time. MINDGO brings these activities into one local workspace and lets users ask questions about their own uploaded documents.

## Proposed solution
A desktop-first web application with a multi-panel interface. A Python backend stores workspace data in SQLite, extracts text from uploaded files, splits it into chunks and retrieves relevant passages. An optional local language model can use those passages to produce a grounded answer.

## Objectives
1. Provide one workspace for knowledge, projects and tasks.
2. Make uploaded text searchable using semantic or lexical retrieval.
3. Use a local LLM option to avoid mandatory paid AI API usage.
4. Demonstrate frontend/backend communication through REST APIs.
5. Present useful workspace statistics and workflow recipes.

## Main technologies
- HTML5: application structure
- CSS3: dark interface, layout, responsive styling and animations
- JavaScript: navigation, UI interactions and API communication
- Python + FastAPI: backend services and REST API
- SQLite: local structured storage
- Sentence Transformers (optional): semantic vector embeddings
- scikit-learn: TF-IDF retrieval fallback
- Ollama (optional): local LLM inference

## System flow
1. User uploads a document in the browser.
2. JavaScript sends the file to the FastAPI backend.
3. Python extracts and stores the document text in SQLite.
4. Text is divided into overlapping chunks.
5. A question is embedded and compared with document chunks when semantic mode is available; otherwise TF-IDF/keyword retrieval is used.
6. Relevant chunks are sent to Ollama when available.
7. The answer and source information are returned to the browser.

## What makes the project useful
- Runs locally and can be demonstrated without a paid API key.
- Combines knowledge retrieval with everyday project/task management.
- Uses a modular frontend and API-based backend.
- Offers a clear upgrade path toward authentication, persistent vector indexing, and real workflow execution.

## Honest scope statement
The current submission is an advanced local MVP. Semantic embeddings and local LLM generation are optional add-ons. Workflow recipes are stored but do not execute external automations. Authentication and production deployment are future development milestones.
