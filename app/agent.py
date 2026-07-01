import os
from typing import Any
import sys
import re
import datetime
import json
from pydantic import BaseModel, Field
from mcp import StdioServerParameters
from google.adk.tools import McpToolset, AgentTool
from google.adk.agents import Agent
from google.adk.models import Gemini
from google.adk.workflow import Workflow, node, Edge, START
from google.adk.events import RequestInput
from google.adk.apps import App
from app.config import config

# ---------------------------------------------------------------------------
# MCP Toolset Setup
# ---------------------------------------------------------------------------
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams

mcp_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server"]
        ),
        timeout=60.0
    )
)

# ---------------------------------------------------------------------------
# Specialized Sub-Agents
# ---------------------------------------------------------------------------
scheme_matcher = Agent(
    name="scheme_matcher",
    model=Gemini(model=config.model),
    instruction=(
        "You are a specialized Welfare Scheme Matcher. Your objective is to find "
        "eligible government schemes for a citizen based on their profile. "
        "You have access to the local MCP server tools. "
        "Use `search_schemes` to discover schemes, `get_scheme_details` to read their rules, "
        "and `verify_eligibility_criteria` to check age and income constraints. "
        "Provide a structured summary of the eligible schemes, their benefits, and "
        "reasons why the citizen qualifies."
    ),
    tools=[mcp_toolset]
)

checklist_generator = Agent(
    name="checklist_generator",
    model=Gemini(model=config.model),
    instruction=(
        "You are a specialized Document & Application Checklist Generator. "
        "Your task is to take a list of eligible welfare schemes and compile a detailed, "
        "step-by-step document checklist and application instructions. "
        "Include common items like identity proof, income certificates, caste certificates, "
        "and specify how to submit them. "
        "Present the final checklist in a user-friendly Markdown format with checkboxes [ ]."
    ),
    tools=[mcp_toolset]
)

# ---------------------------------------------------------------------------
# Orchestrator Coordinator Agent
# ---------------------------------------------------------------------------
orchestrator = Agent(
    name="orchestrator",
    model=Gemini(model=config.model),
    instruction=(
        "You are the main Government Scheme Assistant. "
        "When presented with a user profile (age, income, occupation, state, category), "
        "you must find eligible schemes. "
        "Delegate the task of finding and checking eligibility to the `scheme_matcher` tool. "
        "List the matched schemes and their key benefits clearly, and present them to the user."
    ),
    tools=[
        AgentTool(agent=scheme_matcher)
    ]
)

# ---------------------------------------------------------------------------
# Workflow State Schema
# ---------------------------------------------------------------------------
class SchemeFinderState(BaseModel):
    user_profile: dict = Field(default_factory=dict)
    pii_scrubbed: bool = False
    audit_log: list[dict] = Field(default_factory=list)
    matching_schemes_text: str = ""
    verification_response: str = ""

# ---------------------------------------------------------------------------
# Workflow Nodes
# ---------------------------------------------------------------------------

@node
def security_checkpoint(ctx, node_input: str) -> str:
    """Checks the user profile input for PII, prompt injection, and rules."""
    ctx.state['pii_scrubbed'] = False
    ctx.state['audit_log'] = []
    
    # Try parsing user profile dictionary from JSON string input
    try:
        profile_dict = json.loads(node_input)
    except Exception:
        # Fallback dictionary if the input is not JSON formatted
        profile_dict = {
            "age": 18,
            "income": 0,
            "occupation": "unknown",
            "state": "Any",
            "consent_given": True,
            "raw_text": node_input
        }
    
    # 1. PII Redaction/Scrubbing
    email_pattern = r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+'
    phone_pattern = r'\b\d{10}\b|\b\d{3}[-.\s]??\d{3}[-.\s]??\d{4}\b'
    aadhaar_pattern = r'\b\d{4}[-.\s]??\d{4}[-.\s]??\d{4}\b'
    ssn_pattern = r'\b\d{3}-\d{2}-\d{4}\b'
    
    profile_str = json.dumps(profile_dict)
    scrubbed_profile_str = re.sub(email_pattern, "[EMAIL_REDACTED]", profile_str)
    scrubbed_profile_str = re.sub(phone_pattern, "[PHONE_REDACTED]", scrubbed_profile_str)
    scrubbed_profile_str = re.sub(aadhaar_pattern, "[ID_REDACTED]", scrubbed_profile_str)
    scrubbed_profile_str = re.sub(ssn_pattern, "[ID_REDACTED]", scrubbed_profile_str)
    
    pii_found = scrubbed_profile_str != profile_str
    ctx.state['pii_scrubbed'] = pii_found
    scrubbed_profile = json.loads(scrubbed_profile_str)
    ctx.state['user_profile'] = scrubbed_profile
    
    # 2. Prompt Injection Check
    injection_keywords = [
        "ignore prior instructions", 
        "ignore previous instructions", 
        "system prompt", 
        "override instruction", 
        "bypass safety", 
        "you are now a"
    ]
    input_text = str(node_input).lower()
    injection_detected = any(kw in input_text for kw in injection_keywords)
    
    # 3. Domain Rule: Check for User Consent (consent_given)
    consent_given = scrubbed_profile.get("consent_given", True)
    
    # Log audit event
    audit_event = {
        "timestamp": datetime.datetime.utcnow().isoformat(),
        "pii_detected": pii_found,
        "injection_detected": injection_detected,
        "consent_given": consent_given,
        "severity": "INFO"
    }
    
    if injection_detected:
        audit_event["severity"] = "CRITICAL"
        audit_event["reason"] = "Prompt injection attempt detected."
        ctx.state['audit_log'].append(audit_event)
        ctx.route = "SECURITY_EVENT"
        return "SECURITY_EVENT"
        
    if not consent_given:
        audit_event["severity"] = "WARNING"
        audit_event["reason"] = "User consent not provided."
        ctx.state['audit_log'].append(audit_event)
        ctx.route = "SECURITY_EVENT"
        return "SECURITY_EVENT"
        
    ctx.state['audit_log'].append(audit_event)
    ctx.route = "safe"
    
    # Prepare prompt for orchestrator node
    return f"Identify schemes for citizen profile: {json.dumps(scrubbed_profile)}"

@node
def security_event_handler(ctx, node_input: str) -> dict:
    """Handles security violations and returns a blocked structure."""
    last_log = ctx.state['audit_log'][-1] if ctx.state.get('audit_log') else {}
    return {
        "error_type": "security_violation",
        "message": f"Security checkpoint blocked request. Reason: {last_log.get('reason', 'Safety checks failed')}"
    }

@node(rerun_on_resume=True)
async def human_verification(ctx, node_input: str) -> str:
    """Pauses the workflow to request user confirmation before checklist generation."""
    # Check if we already have the user's response
    interrupt_id = "user_checklist_confirmation"
    response = ctx.resume_inputs.get(interrupt_id)
    
    if response is None:
        # Cache the matched schemes from orchestrator
        ctx.state["matching_schemes_text"] = node_input
        
        message = (
            f"Here are your eligible schemes:\n\n{node_input}\n\n"
            f"Would you like to generate the detailed step-by-step document checklist? "
            f"(Reply 'yes' to proceed, or 'no' to cancel)"
        )
        yield RequestInput(
            interrupt_id=interrupt_id,
            message=message,
            response_schema=str
        )
        return
        
    user_choice = str(response).strip().lower()
    ctx.state["verification_response"] = user_choice
    
    if user_choice == "yes":
        ctx.route = "approved"
        yield "approved"
        return
    else:
        ctx.route = "rejected"
        yield "rejected"
        return

@node(rerun_on_resume=True)
async def generate_checklist(ctx, node_input: str) -> str:
    """Invokes the checklist_generator sub-agent to compile the documentation checklist."""
    profile = ctx.state.get("user_profile", {})
    schemes_text = ctx.state.get("matching_schemes_text", "")
    
    prompt = (
        f"Generate a detailed document checklist and application steps for the following "
        f"user profile:\n{json.dumps(profile, indent=2)}\n\n"
        f"For these matched schemes:\n{schemes_text}"
    )
    
    checklist = await ctx.run_node(checklist_generator, node_input=prompt)
    return checklist

@node
def final_output(ctx, node_input: Any) -> dict:
    """Compiles the final output payload including state audit logs."""
    status = "completed"
    result = node_input
    
    if ctx.state.get("verification_response") == "no":
        status = "cancelled"
        result = "Checklist generation was cancelled by the user."
    elif isinstance(node_input, dict) and node_input.get("error_type") == "security_violation":
        status = "blocked"
        result = node_input.get("message")
        
    return {
        "status": status,
        "result": result,
        "pii_scrubbed": ctx.state.get("pii_scrubbed", False),
        "audit_log": ctx.state.get("audit_log", [])
    }

# ---------------------------------------------------------------------------
# Compile Workflow Graph
# ---------------------------------------------------------------------------
edges = [
    Edge(from_node=START, to_node=security_checkpoint),
    Edge(from_node=security_checkpoint, to_node=orchestrator, route="safe"),
    Edge(from_node=security_checkpoint, to_node=security_event_handler, route="SECURITY_EVENT"),
    Edge(from_node=security_event_handler, to_node=final_output),
    Edge(from_node=orchestrator, to_node=human_verification),
    Edge(from_node=human_verification, to_node=generate_checklist, route="approved"),
    Edge(from_node=human_verification, to_node=final_output, route="rejected"),
    Edge(from_node=generate_checklist, to_node=final_output)
]

scheme_finder_workflow = Workflow(
    name="scheme_finder_workflow",
    description="Welfare scheme matching and application checklist generation workflow.",
    state_schema=SchemeFinderState,
    edges=edges
)

# ---------------------------------------------------------------------------
# App Instance
# ---------------------------------------------------------------------------
root_agent = scheme_finder_workflow

app = App(
    root_agent=scheme_finder_workflow,
    name="app"
)

