from fastapi import FastAPI
from pydantic import BaseModel
from typing import List
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Compliance Copilot API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # For local development
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- 1. Interface Contracts ---

class SubQuestion(BaseModel):
    query: str
    as_of_date: str

class QueryRequest(BaseModel):
    original_question: str
    sub_questions: List[SubQuestion]

class Answer(BaseModel):
    snapshot_date: str
    section_path: str
    answer_text: str

class Section(BaseModel):
    section_id: str
    valid_from: str
    valid_to: str
    path: str
    text: str

class Diff(BaseModel):
    section_id: str
    date_a: str
    date_b: str
    changes: str

# --- 2. Mock Endpoints for Week 1 ---

@app.post("/api/v1/query", response_model=List[Answer])
async def answer_query(request: QueryRequest):
    """Mock endpoint for Brian to test generation and Tony to test UI."""
    return [
        Answer(
            snapshot_date=sq.as_of_date,
            section_path="Title 12 > Chapter X > Part 1026 > Section 1026.1",
            answer_text=f"Mocked temporal answer for '{sq.query}' validated against {sq.as_of_date}."
        ) for sq in request.sub_questions
    ]

@app.get("/api/v1/sections/{section_id}", response_model=List[Section])
async def get_section_versions(section_id: str):
    """Mock endpoint representing Rami's section-version database."""
    return [
        Section(
            section_id=section_id,
            valid_from="2023-01-01",
            valid_to="2024-03-01",
            path="12 CFR 1026.4",
            text="Mocked historical regulation text."
        )
    ]

@app.get("/api/v1/diff", response_model=Diff)
async def get_diff(section_id: str, date_a: str, date_b: str):
    """Mock endpoint for the section-level diff viewer."""
    return Diff(
        section_id=section_id,
        date_a=date_a,
        date_b=date_b,
        changes="Mocked diff output showing textual additions and deletions."
    )