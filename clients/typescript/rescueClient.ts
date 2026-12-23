export type RescueTemplate = {
  id: number;
  prompt_name: string;
  version: number;
  prompt_template: unknown;
  llm_kwargs: {
    model?: string;
    messages?: Array<{ role: string; content: string }>;
    [key: string]: unknown;
  } | null;
  metadata?: Record<string, unknown> | null;
};

export class RescueClient {
  constructor(
    private readonly baseUrl: string = process.env.RESCUE_BASE_URL ?? "",
    private readonly apiKey: string = process.env.RESCUE_API_KEY ?? "",
  ) {
    if (!this.baseUrl || !this.apiKey) {
      throw new Error("RESCUE_BASE_URL and RESCUE_API_KEY are required");
    }
  }

  private headers(): HeadersInit {
    return {
      "Content-Type": "application/json",
      "X-API-KEY": this.apiKey,
    };
  }

  async getTemplate(
    promptName: string,
    options: {
      label?: string;
      version?: number;
      input_variables?: Record<string, string>;
    } = {},
  ): Promise<RescueTemplate> {
    const response = await fetch(`${this.baseUrl.replace(/\/$/, "")}/prompt-templates/${promptName}`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(options),
    });
    if (!response.ok) {
      throw new Error(`Template fetch failed: ${response.status}`);
    }
    return (await response.json()) as RescueTemplate;
  }

  async logRequest(payload: Record<string, unknown>): Promise<{ id: number }> {
    const response = await fetch(`${this.baseUrl.replace(/\/$/, "")}/log-request`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error(`Log request failed: ${response.status}`);
    }
    return (await response.json()) as { id: number };
  }
}

// Cutover sketch:
// const client = new RescueClient();
// const tpl = await client.getTemplate("support-reply", {
//   label: "prod",
//   input_variables: { customer_message: text },
// });
// Pass tpl.llm_kwargs.messages to your OpenAI / Anthropic SDK, then:
// await client.logRequest({ provider, model, input, output, request_start_time, request_end_time, prompt_name, prompt_version_number: tpl.version });
