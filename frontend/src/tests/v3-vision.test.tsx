import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { makeStore } from '../app/store';
import { Composer } from '../features/chat/Composer';
import { MessageBubble } from '../features/chat/MessageBubble';
import { prepareAttachments } from '../features/chat/attachments';
import {
  addPendingAttachments,
  clearPendingAttachments,
  removePendingAttachment,
} from '../features/chat/chatSlice';
import { ModelPicker } from '../features/models/ModelPicker';
import { ModelsTab } from '../features/settings/ModelsTab';
import type { ModelOut, PendingAttachment, ProviderOut } from '../types/voxpilot';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const jsonResponse = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

const PNG_B64 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';

const pending: PendingAttachment = {
  localId: 'att-local-1',
  name: 'sample.png',
  media_type: 'image/png',
  data_base64: PNG_B64,
  size_bytes: 70,
};

const provider: ProviderOut = {
  id: 'p1',
  name: 'Local Ollama',
  kind: 'openai_compatible',
  base_url: 'http://localhost:11434/v1',
  api_key_source: 'none',
  has_api_key: false,
  enabled: true,
  supports_model_discovery: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

const model: ModelOut = {
  provider_id: 'p1',
  provider_name: 'Local Ollama',
  model_id: 'vision-model',
  display_name: 'Vision Model',
  context_window: 8192,
  supports_tools: true,
  supports_vision: false,
  supports_streaming: true,
  supports_stream_usage: true,
  input_cost_per_1m: null,
  output_cost_per_1m: null,
  source: 'manual',
  enabled: true,
  available: true,
};

describe('VoxPilot V3 vision UI', () => {
  it('pending attachment reducers add, remove and clear', () => {
    const store = makeStore();
    store.dispatch(addPendingAttachments([pending]));
    expect(store.getState().chat.pendingAttachments).toHaveLength(1);
    store.dispatch(removePendingAttachment('att-local-1'));
    expect(store.getState().chat.pendingAttachments).toHaveLength(0);
    store.dispatch(addPendingAttachments([pending]));
    store.dispatch(clearPendingAttachments());
    expect(store.getState().chat.pendingAttachments).toHaveLength(0);
  });

  it('composer renders previews, disclosure and removes attachments', () => {
    const onAddFiles = vi.fn();
    const onRemove = vi.fn();
    const onSend = vi.fn();
    render(
      <Composer
        connected={true}
        isGenerating={false}
        webSearchEnabled={false}
        speakInChat={false}
        pendingAttachments={[pending]}
        onAddFiles={onAddFiles}
        onRemoveAttachment={onRemove}
        onToggleWebSearch={vi.fn()}
        onToggleSpeakInChat={vi.fn()}
        onSend={onSend}
        onInterrupt={vi.fn()}
        onStartVoiceCall={vi.fn()}
      />,
    );

    expect(screen.getByTestId('attachment-tray')).toBeInTheDocument();
    expect(screen.getByTestId('attachment-disclosure')).toHaveTextContent(
      /sent only to the selected llm/i,
    );
    expect(screen.getByAltText(/pending attachment sample.png/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /remove sample.png/i }));
    expect(onRemove).toHaveBeenCalledWith('att-local-1');

    // Attachment-only messages can be submitted with empty text.
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    expect(onSend).toHaveBeenCalledWith('');
  });

  it('composer disables image controls when model does not support vision', () => {
    render(
      <Composer
        connected={true}
        isGenerating={false}
        webSearchEnabled={false}
        speakInChat={false}
        imageInputDisabled={true}
        imageDisabledReason="Model does not support images"
        onToggleWebSearch={vi.fn()}
        onToggleSpeakInChat={vi.fn()}
        onSend={vi.fn()}
        onInterrupt={vi.fn()}
        onStartVoiceCall={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: /attach image/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /take photo/i })).toBeDisabled();
    expect(screen.getByTestId('vision-disabled-note')).toHaveTextContent('Images off');
  });

  it('composer attach input forwards only image files', () => {
    const onAddFiles = vi.fn();
    render(
      <Composer
        connected={true}
        isGenerating={false}
        webSearchEnabled={false}
        speakInChat={false}
        onAddFiles={onAddFiles}
        onToggleWebSearch={vi.fn()}
        onToggleSpeakInChat={vi.fn()}
        onSend={vi.fn()}
        onInterrupt={vi.fn()}
        onStartVoiceCall={vi.fn()}
      />,
    );
    const input = screen.getByLabelText(/attach image file/i);
    const png = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'pic.png', {
      type: 'image/png',
    });
    const txt = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    fireEvent.change(input, { target: { files: [png, txt] } });
    expect(onAddFiles).toHaveBeenCalledTimes(1);
    expect(onAddFiles.mock.calls[0][0]).toHaveLength(1);
    expect(onAddFiles.mock.calls[0][0][0].name).toBe('pic.png');
  });

  it('prepareAttachments reads image base64 and rejects bad types and limits', async () => {
    const png = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])], 'a.png', {
      type: 'image/png',
    });
    const bad = new File(['hello'], 'a.txt', { type: 'text/plain' });
    const result = await prepareAttachments([png, bad], []);
    expect(result.attachments).toHaveLength(1);
    expect(result.attachments[0].media_type).toBe('image/png');
    expect(result.attachments[0].data_base64).toBeTruthy();
    expect(result.errors).toHaveLength(1);
    expect(result.errors[0]).toMatch(/unsupported image type/i);

    const four = Array.from({ length: 4 }, (_, i) => ({ ...pending, localId: `x${i}` }));
    const overflow = await prepareAttachments([png], four);
    expect(overflow.attachments).toHaveLength(0);
    expect(overflow.errors[0]).toMatch(/too many images/i);
  });

  it('message bubble renders attached images and opens a preview dialog', () => {
    render(
      <MessageBubble
        message={{
          id: 'u1',
          conversation_id: 'c1',
          role: 'user',
          content: 'Describe this',
          attachments: [
            { id: 'att-1', media_type: 'image/png', data_base64: PNG_B64, size_bytes: 70 },
          ],
          citations: [],
          created_at: '2026-01-01T00:00:00Z',
        }}
      />,
    );
    const image = screen.getByTestId('message-attachment-image');
    expect(image).toHaveAttribute('src', `data:image/png;base64,${PNG_B64}`);
    fireEvent.click(screen.getByRole('button', { name: /open attached image 1/i }));
    const dialog = screen.getByRole('dialog', { name: /image preview/i });
    expect(dialog).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /close image preview/i }));
    expect(screen.queryByRole('dialog', { name: /image preview/i })).not.toBeInTheDocument();
  });

  it('model picker shows vision capability and warning for unsupported models', () => {
    render(
      <ModelPicker
        providers={[provider]}
        models={[model]}
        defaultSelection={{ provider_id: 'p1', model_id: 'vision-model' }}
        selectedProviderId={null}
        selectedModelId={null}
        resolvedProviderId="p1"
        resolvedModelId="vision-model"
        webSearchEnabled={false}
        open={true}
        onToggle={vi.fn()}
        onSelect={vi.fn()}
        onUseDefault={vi.fn()}
        onManage={vi.fn()}
      />,
    );
    expect(screen.getByText(/No vision/)).toBeInTheDocument();
    expect(screen.getByText(/marked as not accepting images/i)).toBeInTheDocument();
  });

  it('settings models tab edits the vision capability', async () => {
    const patchBodies: unknown[] = [];
    const patchedModel: ModelOut = { ...model, supports_vision: true };
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        const req = input instanceof Request ? input : null;
        const method = (init?.method ?? req?.method ?? 'GET').toUpperCase();
        if (url.endsWith('/api/providers') && method === 'GET') {
          return jsonResponse({ providers: [provider] });
        }
        if (url.endsWith('/api/models') && method === 'GET') {
          const current = patchBodies.length > 0 ? patchedModel : model;
          return jsonResponse({
            default: { provider_id: 'p1', model_id: 'vision-model' },
            models: [current],
          });
        }
        if (url.endsWith('/api/providers/p1/models/vision-model') && method === 'PATCH') {
          const raw =
            typeof init?.body === 'string' ? init.body : req ? await req.clone().text() : '';
          const body = raw ? JSON.parse(raw) : null;
          patchBodies.push(body);
          return jsonResponse(patchedModel);
        }
        return jsonResponse({ detail: { code: 'NOT_FOUND', message: 'not found' } }, 404);
      }),
    );

    render(
      <Provider store={makeStore()}>
        <ModelsTab />
      </Provider>,
    );

    await screen.findByText('No vision');
    fireEvent.click(screen.getByRole('button', { name: /edit vision-model/i }));
    fireEvent.change(screen.getByLabelText(/vision support for vision-model/i), {
      target: { value: 'true' },
    });
    fireEvent.click(screen.getByRole('button', { name: /save overrides/i }));
    await waitFor(() => expect(patchBodies).toHaveLength(1));
    expect(patchBodies[0]).toMatchObject({ supports_vision: true });
  });
});
