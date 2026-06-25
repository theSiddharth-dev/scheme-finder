import json
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("scheme-finder-helper")

# Mock database of government welfare schemes
SCHEMES_DB = [
    {
        "name": "PM-KISAN (Pradhan Mantri Kisan Samman Nidhi)",
        "category": "farmer",
        "state": "Any",
        "min_age": 18,
        "max_income": 300000,
        "benefit": "Financial benefit of Rs. 6,000 per year in three equal installments to all landholding farmer families.",
        "documents": ["Landholding papers", "Aadhaar Card", "Bank Account Details"]
    },
    {
        "name": "Post Matric Scholarship Scheme",
        "category": "student",
        "state": "Any",
        "min_age": 15,
        "max_income": 250000,
        "benefit": "Financial assistance to students belonging to SC/ST/OBC categories for post-matric courses.",
        "documents": ["Caste Certificate", "Income Certificate", "Marksheet of qualifying exam", "Aadhaar Card"]
    },
    {
        "name": "National Social Assistance Programme (NSAP)",
        "category": "senior citizen",
        "state": "Any",
        "min_age": 60,
        "max_income": 150000,
        "benefit": "Monthly pension of Rs. 200 to Rs. 500 for elderly citizens below poverty line (BPL).",
        "documents": ["Age Proof Certificate", "BPL Certificate", "Aadhaar Card", "Bank Passbook"]
    },
    {
        "name": "MUDRA Yojana (PMMY)",
        "category": "small business owner",
        "state": "Any",
        "min_age": 18,
        "max_income": 10000000, # Large limit
        "benefit": "Collateral-free loans up to Rs. 10 Lakhs for setting up or expanding small business enterprises.",
        "documents": ["Business Proposal", "Identity Proof", "Address Proof of Business", "Aadhaar Card"]
    },
    {
        "name": "State Student Laptop Subsidy",
        "category": "student",
        "state": "Maharashtra",
        "min_age": 15,
        "max_income": 200000,
        "benefit": "Free laptops provided to meritorious students from low-income families in Maharashtra.",
        "documents": ["Domicile Certificate of Maharashtra", "Income Certificate", "12th Grade Marksheet", "Aadhaar Card"]
    }
]

@mcp.tool()
def search_schemes(category: str, state: str) -> str:
    """Search for welfare schemes by citizen category and state of residence.

    Args:
        category: Citizen category, e.g., 'farmer', 'student', 'senior citizen', 'small business owner', 'job seeker'.
        state: State of residence, e.g., 'Maharashtra', 'Karnataka', 'Delhi', 'California', or 'Any'.
    """
    matches = []
    category_lower = category.lower()
    state_lower = state.lower()
    
    for scheme in SCHEMES_DB:
        # Match category: e.g. "farmer" in "farmer" or "senior citizen" in "senior citizen"
        if category_lower in scheme["category"].lower() or scheme["category"].lower() in category_lower:
            # Match state: either Any or specific match
            if scheme["state"].lower() == "any" or scheme["state"].lower() == state_lower:
                matches.append(scheme)
                
    if not matches:
        return f"No schemes found matching category '{category}' and state '{state}'."
        
    return json.dumps(matches, indent=2)

@mcp.tool()
def get_scheme_details(scheme_name: str) -> str:
    """Retrieve detailed rules, benefits, and required documents for a specific scheme by name.

    Args:
        scheme_name: The exact name of the scheme.
    """
    for scheme in SCHEMES_DB:
        if scheme["name"].lower() == scheme_name.lower():
            return json.dumps(scheme, indent=2)
    return f"Scheme '{scheme_name}' not found."

@mcp.tool()
def verify_eligibility_criteria(scheme_name: str, age: int, income: float) -> str:
    """Perform a check on age and income thresholds for a given scheme.

    Args:
        scheme_name: Name of the scheme to verify.
        age: Age of the citizen.
        income: Annual household income of the citizen.
    """
    selected_scheme = None
    for scheme in SCHEMES_DB:
        if scheme["name"].lower() == scheme_name.lower():
            selected_scheme = scheme
            break
            
    if not selected_scheme:
        return f"Scheme '{scheme_name}' not found for eligibility check."
        
    age_ok = age >= selected_scheme["min_age"]
    income_ok = income <= selected_scheme["max_income"]
    
    result = {
        "scheme": selected_scheme["name"],
        "eligibility": {
            "age": {
                "user_age": age,
                "required_minimum": selected_scheme["min_age"],
                "status": "Eligible" if age_ok else "Ineligible (Too young)"
            },
            "income": {
                "user_income": income,
                "required_maximum": selected_scheme["max_income"],
                "status": "Eligible" if income_ok else "Ineligible (Income exceeds limit)"
            }
        },
        "overall_status": "Eligible" if (age_ok and income_ok) else "Ineligible"
    }
    
    return json.dumps(result, indent=2)

if __name__ == "__main__":
    mcp.run()
