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

export type RescuePublishResult = {
  id: number;
  prompt_name: string;
  prompt_version_id: number;
  version_number: number;
  tags: string[];
  prompt_template: unknown;
  release_labels: string[];
  metadata?: Record<string, unknown> | null;
  commit_message?: string | null;
};

export class RescueClient {
  private readonly baseUrl: string;
  private readonly apiKey: string;

  constructor(
    baseUrl: string = process.env.RESCUE_BASE_URL ?? "",
    apiKey: string = process.env.RESCUE_API_KEY ?? "",
  ) {
    this.baseUrl = baseUrl;
    this.apiKey = apiKey;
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

  async publish(
    promptName: string,
    promptTemplate: Record<string, unknown>,
    options: {
      commit_message?: string;
      metadata?: Record<string, unknown>;
      release_labels?: string[];
      tags?: string[];
    } = {},
  ): Promise<RescuePublishResult> {
    const response = await fetch(`${this.baseUrl.replace(/\/$/, "")}/rest/prompt-templates`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({
        prompt_template: { prompt_name: promptName, tags: options.tags ?? [] },
        prompt_version: {
          prompt_template: promptTemplate,
          commit_message: options.commit_message,
          metadata: options.metadata,
        },
        release_labels: options.release_labels,
      }),
    });
    if (!response.ok) {
      throw new Error(`Publish failed: ${response.status}`);
    }
    return (await response.json()) as RescuePublishResult;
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
