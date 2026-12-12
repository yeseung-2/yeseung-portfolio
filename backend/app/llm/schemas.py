from pydantic import BaseModel, Field


class GenerationConfig(BaseModel):
    temperature: float | None = None
    max_output_tokens: int | None = None
    top_p: float | None = None


class GenerateInput(BaseModel):
    system_prompt: str
    user_prompt: str
    model_id: str
    config: GenerationConfig | None = None


class GenerateOutput(BaseModel):
    text: str
    provider: str
    model: str
    latency_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None


class ModelInfo(BaseModel):
    model_id: str
    display_name: str | None = None
    description: str | None = None