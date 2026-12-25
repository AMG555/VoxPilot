import { Plus, Settings, Trash2, Volume2, X } from 'lucide-react';
import type { ConversationSummary, VoiceProfile } from '../../types/voxpilot';

interface Props {
  conversations: ConversationSummary[];
  activeId: string | null;
  open: boolean;
  selectedVoice?: VoiceProfile;
  onClose: () => void;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onOpenVoices: () => void;
  onOpenSettings: () => void;
}

type GroupLabel = 'Today' | 'Yesterday' | 'Previous 7 Days' | 'Older';

function bucketLabel(iso: string): GroupLabel {
  const date = new Date(iso);
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const itemDay = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const diffDays = Math.floor((startToday - itemDay) / 86_400_000);
  if (diffDays <= 0) return 'Today';
  if (diffDays === 1) return 'Yesterday';
  if (diffDays <= 7) return 'Previous 7 Days';
  return 'Older';
}

export function DayGroupedSidebar({
  conversations,
  activeId,
  open,
  selectedVoice,
  onClose,
  onNewChat,
  onSelect,
  onDelete,
  onOpenVoices,
  onOpenSettings,
}: Props) {
  const groups = new Map<GroupLabel, ConversationSummary[]>();
  const order: GroupLabel[] = ['Today', 'Yesterday', 'Previous 7 Days', 'Older'];
  for (const label of order) groups.set(label, []);
  for (const item of conversations) {
    groups.get(bucketLabel(item.updated_at))?.push(item);
  }

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-black/60 backdrop-blur-xs lg:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}
      <aside
        aria-label="Conversations"
        className={`vp-surface fixed inset-y-0 left-0 z-40 flex w-72 flex-col border-r transition-transform duration-200 lg:static lg:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between gap-2 px-3 py-3 border-b border-[var(--vp-border)]">
          <div className="flex items-center gap-2.5">
            <span className="h-2.5 w-2.5 rounded-full bg-sky-400 shadow-[0_0_10px_#38bdf8]" />
            <span className="text-sm font-semibold tracking-tight">VoxPilot</span>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onNewChat}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium hover:bg-white/10 transition-colors cursor-pointer"
              title="New conversation"
            >
              <Plus className="h-4 w-4" />
              New chat
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 hover:bg-white/10 lg:hidden cursor-pointer"
              aria-label="Close sidebar"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-2 py-3 space-y-4">
          {conversations.length === 0 ? (
            <p className="px-3 py-6 text-xs text-[var(--vp-muted)]">
              No saved conversations yet. Start speaking or type a message.
            </p>
          ) : (
            order.map((label) => {
              const items = groups.get(label) ?? [];
              if (items.length === 0) return null;
              return (
                <div key={label}>
                  <h2 className="px-2.5 pb-1 text-[11px] font-medium uppercase tracking-wider text-[var(--vp-muted)]">
                    {label}
                  </h2>
                  <ul className="space-y-0.5">
                    {items.map((conv) => {
                      const active = conv.id === activeId;
                      return (
                        <li key={conv.id} className="group relative flex items-center">
                          <button
                            type="button"
                            onClick={() => {
                              onSelect(conv.id);
                              onClose();
                            }}
                            className={`w-full truncate rounded-lg px-2.5 py-2 pr-8 text-left text-sm transition-colors cursor-pointer ${
                              active
                                ? 'bg-sky-500/15 text-sky-400 font-medium'
                                : 'hover:bg-white/5'
                            }`}
                            title={conv.title}
                          >
                            {conv.title}
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onDelete(conv.id);
                            }}
                            aria-label={`Delete ${conv.title}`}
                            className="absolute right-1.5 rounded p-1 text-[var(--vp-muted)] opacity-0 group-hover:opacity-100 focus:opacity-100 hover:text-rose-400 transition-opacity cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              );
            })
          )}
        </div>

        <div className="border-t border-[var(--vp-border)] p-2.5 space-y-1.5">
          <button
            type="button"
            onClick={() => {
              onOpenVoices();
              onClose();
            }}
            className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs hover:bg-white/5 transition-colors cursor-pointer"
          >
            <span className="flex items-center gap-2 truncate">
              <Volume2 className="h-4 w-4 text-sky-400 shrink-0" />
              <span className="truncate font-medium">
                {selectedVoice?.name ?? 'Select Voice'}
              </span>
            </span>
            <span className="ml-2 rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-medium text-sky-400">
              {selectedVoice?.source === 'voxpersona' ? 'Cloned' : 'Preset'}
            </span>
          </button>

          <button
            type="button"
            onClick={() => {
              onOpenSettings();
              onClose();
            }}
            className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs text-[var(--vp-muted)] hover:text-[var(--vp-text)] hover:bg-white/5 transition-colors cursor-pointer"
          >
            <span className="flex items-center gap-2">
              <Settings className="h-4 w-4" />
              Settings & Hardware
            </span>
            <span className="text-[10px] text-emerald-400 font-medium">$0/min speech</span>
          </button>
        </div>
      </aside>
    </>
  );
}
