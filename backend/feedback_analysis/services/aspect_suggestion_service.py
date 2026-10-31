"""
Aspect Suggestion Service

Generates high-level aspect categories from a sample of customer comments.
This is a one-time suggestion pass that runs before the main analysis.

Step 2 of the workflow:
- Picks a deterministic, de-duplicated, evenly spread sample (up to 300
  comments, each truncated) so the long tail of topics is visible and repeated
  runs on the same upload agree
- Uses constrained prompt to identify domain and suggest product/service areas
  (never intent buckets such as "Feature Requests" or "Bugs")
- Returns 8-14 aspects, each with a one-line scope description that the
  per-comment classifier sees
"""

import logging
import re
from typing import List, Dict, Any, Optional
import json

from aiCore.services.completion_service import generate_completions

logger = logging.getLogger(__name__)

# Comment-type buckets and vague catch-alls: never valid product areas.
GENERIC_TERMS = {
    "experience", "overall", "overall experience", "user experience", "service quality", "quality",
    "service", "general", "general feedback", "other", "others", "miscellaneous", "feature requests",
    "feature request", "bugs", "bug reports", "bugs & issues", "bugs & stability", "issues", "complaints",
    "suggestions", "praise", "questions", "feedback",
}


class AspectSuggestionService:
    """Service for generating aspect suggestions from comment samples."""
    
    def __init__(self):
        self.sample_size_min = 50
        self.sample_size_max = 300
        self.sample_char_limit = 300
        self.target_aspect_count = 10
        self.discovery_token_budgets = (12000, 20000)
    
    async def suggest_aspects(self, comments: List[str], company_name: Optional[str] = None,
                             user_id: Optional[str] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Generate aspect suggestions from a sample of comments.
        
        Args:
            comments: Full list of comments
            company_name: Optional company name for context
            
        Returns:
            Dictionary with:
            {
                "identified_domain": str,
                "suggested_aspects": List[str],
                "sample_size": int,
                "total_comments": int
            }
        """
        if not comments:
            raise ValueError("Comments list cannot be empty")
        
        # Step 1: Sample comments (50-100)
        sample_comments = self._sample_comments(comments)
        logger.debug(
            "Sampled comments for aspect suggestion",
            extra={"sample_size": len(sample_comments), "total_comments": len(comments)},
        )
        
        # Step 2: Build prompt with sample
        prompt = self._build_aspect_suggestion_prompt(sample_comments)
        
        # Step 3: Call LLM with constrained prompt. gpt-5-mini reasons before it
        # answers; over a 300-comment sample the old 4000-token default could be
        # spent entirely on reasoning (empty content), which silently pushed the
        # upload onto a generic domain template. Retry once with a larger budget.
        # generate_completions returns an error Response (not a tuple) on failure.
        parsed_result = None
        for attempt, max_tokens in enumerate(self.discovery_token_budgets, start=1):
            out = await generate_completions(
                prompt, max_tokens=max_tokens, user_id=user_id, project_id=project_id,
                task_type="aspect_suggestion",
            )
            if isinstance(out, tuple):
                parsed_result = self._parse_llm_response(out[0])
                break
            logger.warning("Aspect suggestion attempt %d/%d failed (max_tokens=%d)",
                           attempt, len(self.discovery_token_budgets), max_tokens)
        if parsed_result is None:
            raise ConnectionError("Aspect suggestion LLM call failed")

        # Step 4: Validate and normalize response
        validated_result = self._validate_aspect_suggestions(parsed_result)

        logger.info(
            "Aspect suggestion completed",
            extra={
                "domain": validated_result["identified_domain"],
                "aspect_count": len(validated_result["suggested_aspects"]),
            },
        )

        # Add metadata
        validated_result['sample_size'] = len(sample_comments)
        validated_result['total_comments'] = len(comments)

        return validated_result
    
    def _sample_comments(self, comments: List[str]) -> List[str]:
        """Deterministic, de-duplicated, evenly spread sample (at most sample_size_max).

        Random sampling made two runs on the same upload disagree and, at 50-100
        comments, routinely missed topics under ~5% share. Evenly spaced picks
        over the de-duplicated list cover the file from start to end (exports
        are often grouped by date/channel), and truncation keeps the prompt
        bounded.
        """
        seen = set()
        unique: List[str] = []
        for c in comments:
            text = " ".join(str(c or "").split())
            key = text.lower()
            if len(key) < 3 or key in seen:
                continue
            seen.add(key)
            unique.append(text)
        if len(unique) > self.sample_size_max:
            step = len(unique) / self.sample_size_max
            unique = [unique[int(i * step)] for i in range(self.sample_size_max)]
        return [c if len(c) <= self.sample_char_limit else c[: self.sample_char_limit].rsplit(" ", 1)[0] + "..."
                for c in unique]

    def _build_aspect_suggestion_prompt(self, sample_comments: List[str]) -> str:
        """
        Build the aspect suggestion prompt.
        
        Uses the highly constrained prompt to identify domain and suggest aspects.
        
        Args:
            sample_comments: Sampled comments for analysis
            
        Returns:
            Formatted prompt string
        """
        # Format comments with clear numbering
        formatted_comments = []
        for i, comment in enumerate(sample_comments):
            formatted_comments.append(f"{i+1}. {comment}")
        
        comments_text = "\n".join(formatted_comments)
        
        prompt = """You are an expert product analyst and domain specialist.

Your task is to analyze the following customer comments and do TWO things:
1) Identify the industry or service domain the feedback belongs to.
2) Define the set of PRODUCT / SERVICE AREAS customers talk about, so that every
   comment can later be filed under one or more of them.

CRITICAL: Derive areas from the actual comments, don't invent generic categories.

WHAT AN AREA IS:
- A concrete part of the product or service experience: a feature, a workflow,
  a touchpoint or an operational aspect (e.g. "Receipt Scanning", "Delivery Time",
  "Refunds", "Mobile App", "Customer Support", "Pricing & Fees").
- NOT a type of comment. Never create areas like "Feature Requests", "Bugs",
  "Bugs & Stability", "Complaints", "Suggestions", "Praise", "Questions",
  "General Feedback", "Other", "User Experience" or "Overall Experience" - a bug
  report or feature request belongs to the area it is about.

INSTRUCTIONS:
Step 1: Read all comments and note what each one is about.
Step 2: Group recurring topics; use the words customers use (e.g. "the screener",
        "screener tool", "stock screener" -> "Stock Screener").
Step 3: Make the areas mutually exclusive - two areas must not cover the same thing.
Step 4: Together the areas should cover at least 90% of the comments; keep a
        smaller area if it is clearly distinct and recurring (even ~3% of comments).
Step 5: Write a one-line description of what each area covers, so a reviewer could
        file an ambiguous comment correctly.

NAMING RULES:
- 1-4 words, noun phrases, specific to this product/domain
- Use the terminology that appears IN the comments
- Merge synonyms; don't split one area into near-duplicates

Generate 8-14 areas depending on the variety of topics.

Customer comments:
{comments}

Return ONLY valid JSON in the following format:

{{
  "identified_domain": "industry_or_service_domain",
  "aspects": [
    {{"name": "Area name", "description": "what comments about this area discuss"}}
  ]
}}
""".format(comments=comments_text)

        return prompt
    
    def _parse_llm_response(self, llm_output: Any) -> Dict[str, Any]:
        """
        Parse LLM response into structured format.
        
        Args:
            llm_output: Raw LLM output (string or dict)
            
        Returns:
            Parsed dictionary with identified_domain and suggested_aspects
        """
        # Handle string output
        if isinstance(llm_output, str):
            # Try to extract JSON from string
            try:
                # Remove markdown code blocks if present
                cleaned = llm_output.strip()
                if cleaned.startswith("```json"):
                    cleaned = cleaned[7:]
                elif cleaned.startswith("```"):
                    cleaned = cleaned[3:]
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                cleaned = cleaned.strip()
                
                parsed = json.loads(cleaned)
            except json.JSONDecodeError as e:
                logger.exception("Failed to parse LLM response as JSON")
                raise ValueError(f"Invalid JSON response from LLM: {str(e)}")
        elif isinstance(llm_output, dict):
            parsed = llm_output
        else:
            raise ValueError(f"Unexpected LLM output type: {type(llm_output)}")
        
        return parsed
    
    def _validate_aspect_suggestions(self, parsed_result: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validate and normalize aspect suggestions.
        
        Args:
            parsed_result: Parsed LLM response
            
        Returns:
            Validated and normalized result
        """
        # Validate structure
        if not isinstance(parsed_result, dict):
            raise ValueError("LLM response must be a dictionary")
        
        # Validate identified_domain
        domain = parsed_result.get("identified_domain")
        if not domain or not isinstance(domain, str):
            logger.warning("Missing or invalid identified_domain, using 'General'")
            domain = "General"
        else:
            domain = domain.strip()
        
        # Validate aspects: new shape [{"name", "description"}]; the old
        # "suggested_aspects": [str] shape is still accepted.
        aspects = parsed_result.get("aspects")
        if aspects is None:
            aspects = parsed_result.get("suggested_aspects", [])
        if not isinstance(aspects, list):
            logger.warning("aspects is not a list, using empty list")
            aspects = []

        cleaned_aspects = []
        descriptions: Dict[str, str] = {}
        for aspect in aspects:
            if isinstance(aspect, dict):
                name, desc = str(aspect.get("name") or "").strip(), str(aspect.get("description") or "").strip()
            elif isinstance(aspect, str):
                name, desc = aspect.strip(), ""
            else:
                continue
            # Models sometimes emit non-breaking/figure hyphens ("Wi‑Fi").
            name = re.sub(r"[‐-―−]", "-", name)
            if not name or name.lower() in GENERIC_TERMS or name.lower() in {a.lower() for a in cleaned_aspects}:
                continue
            cleaned_aspects.append(name)
            if desc:
                descriptions[name] = desc
        
        # Allow 6-15 aspects for comprehensive coverage
        if len(cleaned_aspects) > 15:
            logger.warning(f"Too many aspects ({len(cleaned_aspects)}), limiting to 15")
            cleaned_aspects = cleaned_aspects[:15]
        elif len(cleaned_aspects) < 6:
            logger.warning(f"Too few aspects ({len(cleaned_aspects)}), may need review")
        
        if not cleaned_aspects:
            raise ValueError(
                "LLM returned no valid aspects. Ensure Azure OpenAI is configured "
                "and the model can analyse the provided comments."
            )

        return {
            "identified_domain": domain,
            "suggested_aspects": cleaned_aspects,
            "aspect_descriptions": {a: descriptions[a] for a in cleaned_aspects if a in descriptions},
        }


# Global service instance
_aspect_suggestion_service = None

def get_aspect_suggestion_service() -> AspectSuggestionService:
    """Get the global aspect suggestion service instance."""
    global _aspect_suggestion_service
    if _aspect_suggestion_service is None:
        _aspect_suggestion_service = AspectSuggestionService()
    return _aspect_suggestion_service
