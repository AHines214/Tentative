import React, { useEffect, useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { Event } from '../types';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { formatDateTimeLong } from '../utils/format';
import { Modal } from '../components/Modal';
import { ChangeHistoryModal } from '../components/ChangeHistoryModal';
import {
  Calendar,
  Clock,
  MapPin,
  Users,
  Sparkles,
  Share2,
  MessageSquare,
  Repeat,
  History,
  CheckCircle2,
  AlertTriangle,
  UserPlus,
  ShieldAlert,
  Download,
  ExternalLink,
  Trash2,
} from 'lucide-react';

export const EventDetailsPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { user } = useAuth();
  const { showToast } = useToast();

  const [event, setEvent] = useState<Event | null>(null);
  const [polls, setPolls] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  // Modals
  const [isCancelModalOpen, setIsCancelModalOpen] = useState(false);
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [isCohostModalOpen, setIsCohostModalOpen] = useState(false);
  const [isBlockModalOpen, setIsBlockModalOpen] = useState(false);
  const [isHistoryModalOpen, setIsHistoryModalOpen] = useState(false);

  const [cohostInput, setCohostInput] = useState('');
  const [blockInput, setBlockInput] = useState('');
  const [googleCalendarUrl, setGoogleCalendarUrl] = useState('');
  const [creatingBackup, setCreatingBackup] = useState(false);
  const [savingWindow, setSavingWindow] = useState(false);
  const [windowStart, setWindowStart] = useState('09:00');
  const [windowEnd, setWindowEnd] = useState('18:00');
  const [windowCapacity, setWindowCapacity] = useState('');
  const [calendarActionBusy, setCalendarActionBusy] = useState(false);

  const downloadText = (text: string, filename: string, type: string) => {
    const url = URL.createObjectURL(new Blob([text], { type }));
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleDownloadIcs = async () => {
    if (!event) return;
    try {
      const ics = await api.getEventIcs(event.id);
      downloadText(ics, `tentative-${event.id}.ics`, 'text/calendar;charset=utf-8');
    } catch (err: any) {
      showToast(err.message || 'Failed to export calendar event', 'error');
    }
  };

  const handleDownloadBackup = async () => {
    if (!event) return;
    setCreatingBackup(true);
    try {
      const [rsvpSummary, heatmap] = await Promise.all([
        api.getRsvpSummary(event.id),
        api.getHeatmap(event.id),
      ]);
      const backup = await api.createEventBackup({
        event_id: event.id,
        ...event,
        participants: (rsvpSummary.rsvps || []).map((rsvp: any) => ({
          name: rsvp.participant_name,
          status: rsvp.status,
          waitlist_position: rsvp.waitlist_position,
        })),
        availability: heatmap,
      });
      downloadText(JSON.stringify(backup, null, 2), `tentative-event-${event.id}-backup.json`, 'application/json');
      showToast('Event backup downloaded.', 'success');
    } catch (err: any) {
      showToast(err.message || 'Failed to create event backup', 'error');
    } finally {
      setCreatingBackup(false);
    }
  };

  const handleConnectGoogleCalendar = async () => {
    setCalendarActionBusy(true);
    try {
      const connection = await api.getGoogleCalendarConnectUrl('both', undefined, undefined, `/events/${event?.id}`);
      if (!connection.configured || !connection.authorization_url) {
        showToast('Google Calendar is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in the backend environment.', 'error');
        return;
      }
      window.location.assign(connection.authorization_url);
    } catch (err: any) {
      showToast(err.message || 'Could not start Google Calendar connection', 'error');
    } finally {
      setCalendarActionBusy(false);
    }
  };

  const handleAddToConnectedCalendar = async () => {
    if (!event) return;
    setCalendarActionBusy(true);
    try {
      const result = await api.addEventToConnectedCalendar(event.id);
      showToast(result.html_link ? 'Event added to Google Calendar.' : 'Event added to connected Google Calendar.', 'success');
    } catch (err: any) {
      showToast(err.message || 'Could not add event to connected calendar', 'error');
    } finally {
      setCalendarActionBusy(false);
    }
  };

  const fetchEvent = async () => {
    if (!id) return;
    try {
      const data = await api.getEvent(id);
      setEvent(data);
      setWindowStart(data.daily_start_time);
      setWindowEnd(data.daily_end_time);
      setWindowCapacity(data.capacity_limit == null ? '' : String(data.capacity_limit));
      api.getEventPolls(id).then(setPolls).catch(() => setPolls([]));
      if (data.status === 'finalized') {
        api.getGoogleCalendarUrl(id).then((res) => setGoogleCalendarUrl(res.url)).catch(() => {});
      }
    } catch (err: any) {
      showToast(err.message || 'Error loading event', 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleSaveEventWindow = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id) return;
    setSavingWindow(true);
    try {
      await api.alterEventAsCohost(
        id,
        windowStart,
        windowEnd,
        windowCapacity.trim() ? Number(windowCapacity) : undefined,
      );
      showToast('Event window updated.', 'success');
      await fetchEvent();
    } catch (err: any) {
      showToast(err.message || 'Failed to update event window', 'error');
    } finally {
      setSavingWindow(false);
    }
  };

  useEffect(() => {
    fetchEvent();
  }, [id]);

  const handleCancelEvent = async () => {
    if (!id) return;
    try {
      await api.cancelEvent(id);
      showToast('Event canceled. Participants notified.', 'info');
      setIsCancelModalOpen(false);
      fetchEvent();
    } catch (err: any) {
      showToast(err.message || 'Failed to cancel event', 'error');
    }
  };

  const handleDeleteEvent = async () => {
    if (!id) return;
    try {
      await api.deleteEvent(id);
      showToast('Event permanently deleted.', 'info');
      navigate('/events');
    } catch (err: any) {
      showToast(err.message || 'Failed to delete event', 'error');
    }
  };

  const handleAddCohost = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id || !cohostInput.trim()) return;
    try {
      const res = await api.addCoHost(id, cohostInput.trim());
      showToast(res.message, 'success');
      setCohostInput('');
      setIsCohostModalOpen(false);
      fetchEvent();
    } catch (err: any) {
      showToast(err.message || 'Failed to add co-host', 'error');
    }
  };

  const handleBlockUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id || !blockInput.trim()) return;
    try {
      const res = await api.blockUser(id, blockInput.trim());
      showToast(res.message, 'info');
      setBlockInput('');
      setIsBlockModalOpen(false);
    } catch (err: any) {
      showToast(err.message || 'Failed to block user', 'error');
    }
  };

  if (loading) {
    return (
      <div className="max-w-5xl mx-auto px-4 py-16 text-center text-slate-500 animate-pulse">
        Loading orbit details...
      </div>
    );
  }

  if (!event) {
    return (
      <div className="max-w-md mx-auto px-4 py-16 text-center space-y-4">
        <h2 className="text-xl font-bold text-white">Event Not Found</h2>
        <Link to="/events" className="text-xs text-cosmic-cyan hover:underline">
          Return to My Events
        </Link>
      </div>
    );
  }

  const isHost = event.is_host;
  const isCohost = event.is_cohost;
  const canManage = isHost || isCohost;
  const shareToken = event.active_token || 'demo-orbit-2026';

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      {/* Event Header Card */}
      <div className="glass-panel p-6 sm:p-8 rounded-3xl border border-white/10 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center space-x-2">
            <span
              className={`px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider ${
                event.status === 'finalized'
                  ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                  : event.status === 'canceled'
                  ? 'bg-red-500/20 text-red-400 border border-red-500/30'
                  : 'bg-cosmic-purple/20 text-purple-300 border border-purple-500/30'
              }`}
            >
              {event.status === 'collecting' ? 'Collecting Responses' : event.status}
            </span>
            {event.capacity_limit && (
              <span className="px-3 py-1 rounded-full text-xs bg-white/5 border border-white/10 text-slate-300 font-mono">
                Cap: {event.capacity_limit} attendees
              </span>
            )}
            {event.is_hidden_details && event.status !== 'finalized' && (
              <span className="px-3 py-1 rounded-full text-xs bg-amber-500/20 text-amber-300 border border-amber-500/30">
                Surprise Party Mode
              </span>
            )}
          </div>

          {/* Quick Host Actions */}
          {canManage && (
            <div className="flex items-center space-x-2">
              <button
                onClick={() => setIsHistoryModalOpen(true)}
                className="p-2 rounded-xl bg-white/5 hover:bg-white/10 text-slate-400 hover:text-white border border-white/10 transition-colors"
                title="Change History"
                aria-label="View change history"
              >
                <History className="w-4 h-4" />
              </button>
              {isHost && (
                <button
                  onClick={() => setIsCohostModalOpen(true)}
                  className="px-3 py-1.5 rounded-xl bg-white/5 hover:bg-white/10 text-xs font-medium text-slate-300 hover:text-white border border-white/10 flex items-center space-x-1.5 transition-colors"
                >
                  <UserPlus className="w-3.5 h-3.5 text-cosmic-cyan" />
                  <span>Co-Hosts</span>
                </button>
              )}
              {event.status !== 'canceled' && (
                <button
                  onClick={() => setIsCancelModalOpen(true)}
                  className="px-3 py-1.5 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-xs font-semibold text-red-400 border border-red-500/20 transition-colors"
                >
                  Cancel Event
                </button>
              )}
              {isHost && (
                <button
                  onClick={() => setIsDeleteModalOpen(true)}
                  className="p-2 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-red-400 border border-red-500/20 transition-colors"
                  title="Permanently Delete Event"
                  aria-label="Permanently delete event"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              )}
            </div>
          )}
        </div>

        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-white">{event.title}</h1>
          <p className="text-xs sm:text-sm text-slate-400 mt-1 max-w-3xl leading-relaxed">
            {event.description || 'No description provided.'}
          </p>
        </div>

        <div className="flex flex-wrap gap-4 pt-3 border-t border-white/10 text-xs text-slate-400">
          {event.location && (
            <div className="flex items-center space-x-1.5 text-slate-300">
              <MapPin className="w-4 h-4 text-cosmic-purple" />
              <span>{event.location}</span>
            </div>
          )}
          <div className="flex items-center space-x-1.5">
            <Clock className="w-4 h-4 text-cosmic-cyan" />
            <span>Timezone: {event.timezone}</span>
          </div>
          <div className="flex items-center space-x-1.5">
            <Users className="w-4 h-4 text-cosmic-pink" />
            <span>
              Host: <strong className="text-white">{event.creator_name || 'Host'}</strong>
              {event.co_hosts.length > 0 && ` (Co-hosts: ${event.co_hosts.join(', ')})`}
            </span>
          </div>
        </div>
      </div>

      {/* Finalized Banner if event is finalized */}
      {event.status === 'finalized' && event.finalized_start_time && (
        <div className="p-6 rounded-3xl glass-panel border border-emerald-500/30 bg-emerald-950/20 shadow-2xl flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start space-x-3.5">
            <div className="w-10 h-10 rounded-2xl bg-emerald-500/20 text-emerald-400 flex items-center justify-center shrink-0">
              <CheckCircle2 className="w-6 h-6" />
            </div>
            <div>
              <div className="text-[10px] uppercase font-bold tracking-wider text-emerald-400">
                Orbit Locked & Finalized
              </div>
              <div className="text-base sm:text-lg font-bold text-white mt-0.5">
                {formatDateTimeLong(event.finalized_start_time)}
              </div>
              <div className="text-xs text-slate-400 mt-0.5">
                Location: {event.location || 'Online'}
              </div>
            </div>
          </div>

          <div className="flex items-center space-x-2">
            <button
              type="button"
              onClick={handleDownloadIcs}
              className="px-4 py-2 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-semibold text-white border border-white/10 flex items-center space-x-1.5 transition-colors"
            >
              <Download className="w-3.5 h-3.5 text-cosmic-cyan" />
              <span>Export .ics</span>
            </button>
            {googleCalendarUrl && (
              <a
                href={googleCalendarUrl}
                target="_blank"
                rel="noreferrer"
                className="px-4 py-2 rounded-xl bg-emerald-500/20 hover:bg-emerald-500/30 text-xs font-semibold text-emerald-300 border border-emerald-500/30 flex items-center space-x-1.5 transition-colors"
              >
                <ExternalLink className="w-3.5 h-3.5" />
                <span>Google Calendar</span>
              </a>
            )}
            {user && (
              <button type="button" onClick={handleAddToConnectedCalendar} disabled={calendarActionBusy}
                className="px-4 py-2 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-semibold text-white border border-white/10 transition-colors disabled:opacity-50">
                {calendarActionBusy ? 'Adding...' : 'Add to Connected Calendar'}
              </button>
            )}
          </div>
        </div>
      )}

      {canManage && (
        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleDownloadBackup}
            disabled={creatingBackup}
            aria-label="Download Event Backup (JSON)"
            className="px-4 py-2.5 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-semibold text-white border border-white/10 flex items-center space-x-2 transition-colors disabled:opacity-50"
          >
            <Download className="w-4 h-4" aria-hidden="true" />
            <span>{creatingBackup ? 'Creating Backup...' : 'Download Event Backup (JSON)'}</span>
          </button>
        </div>
      )}

      {user && (
        <div className="flex justify-end">
          <button type="button" onClick={handleConnectGoogleCalendar} disabled={calendarActionBusy}
            className="px-4 py-2.5 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-semibold text-white border border-white/10 transition-colors disabled:opacity-50">
            {calendarActionBusy ? 'Connecting...' : 'Connect Google Calendar'}
          </button>
        </div>
      )}

      {canManage && (
        <form onSubmit={handleSaveEventWindow} className="glass-panel p-6 rounded-3xl border border-white/10 space-y-4">
          <div>
            <h2 className="text-sm font-bold text-white">Event Window & Capacity</h2>
            <p className="mt-1 text-xs text-slate-400">Hosts and co-hosts can change the availability window and attendee limit.</p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <label className="block text-xs font-semibold text-slate-300">Window starts
              <input type="time" required aria-label="Event window start" value={windowStart}
                onChange={(e) => setWindowStart(e.target.value)}
                className="mt-1.5 w-full px-4 py-2.5 rounded-2xl bg-white/5 border border-white/10 text-white text-xs" />
            </label>
            <label className="block text-xs font-semibold text-slate-300">Window ends
              <input type="time" required aria-label="Event window end" value={windowEnd}
                onChange={(e) => setWindowEnd(e.target.value)}
                className="mt-1.5 w-full px-4 py-2.5 rounded-2xl bg-white/5 border border-white/10 text-white text-xs" />
            </label>
            <label className="block text-xs font-semibold text-slate-300">Capacity limit
              <input type="number" min="1" aria-label="Event capacity limit" value={windowCapacity}
                onChange={(e) => setWindowCapacity(e.target.value)} placeholder="Unlimited"
                className="mt-1.5 w-full px-4 py-2.5 rounded-2xl bg-white/5 border border-white/10 text-white text-xs" />
            </label>
          </div>
          <div className="flex justify-end">
            <button type="submit" disabled={savingWindow}
              className="px-5 py-2 rounded-full bg-white text-black text-xs font-bold hover:bg-zinc-200 disabled:opacity-50">
              {savingWindow ? 'Saving...' : 'Save Event Window'}
            </button>
          </div>
        </form>
      )}

      {polls.length > 0 && (
        <section aria-labelledby="saved-polls-heading" className="glass-panel p-6 rounded-3xl border border-white/10 space-y-4">
          <h2 id="saved-polls-heading" className="text-sm font-bold text-white">Event Polls</h2>
          {polls.map((poll) => (
            <div key={poll.id} className="rounded-2xl bg-white/[0.03] border border-white/5 p-4 space-y-2">
              <div className="flex flex-wrap justify-between gap-2">
                <h3 className="text-xs font-semibold text-white">{poll.question}</h3>
                <span className="text-[10px] uppercase tracking-wide text-slate-400">{poll.category}</span>
              </div>
              <ul className="flex flex-wrap gap-2" aria-label={`Options for ${poll.question}`}>
                {poll.options.map((option: string) => <li key={option} className="px-3 py-1 rounded-lg bg-white/5 text-xs text-slate-300">{option}</li>)}
              </ul>
            </div>
          ))}
        </section>
      )}

      {/* Primary Action Matrix Navigation */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
        {/* Heatmap Card */}
        <Link
          to={`/events/${event.id}/heatmap`}
          className="glass-panel p-6 rounded-3xl border border-white/10 hover:border-cosmic-purple/50 transition-all flex flex-col justify-between group"
        >
          <div className="space-y-3">
            <div className="w-10 h-10 rounded-2xl bg-cosmic-purple/20 text-cosmic-purple flex items-center justify-center group-hover:scale-110 transition-transform">
              <Sparkles className="w-5 h-5" />
            </div>
            <h3 className="text-base font-bold text-white group-hover:text-cosmic-cyan transition-colors">
              Availability Heatmap
            </h3>
            <p className="text-xs text-slate-400">
              View everyone's overlaid schedules with ranked overlap recommendations.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-white/5 text-xs text-cosmic-purple font-semibold flex items-center space-x-1">
            <span>Explore Heatmap</span>
            <span>→</span>
          </div>
        </Link>

        {/* Paint Availability */}
        <Link
          to={`/events/${event.id}/respond`}
          className="glass-panel p-6 rounded-3xl border border-white/10 hover:border-cosmic-cyan/50 transition-all flex flex-col justify-between group"
        >
          <div className="space-y-3">
            <div className="w-10 h-10 rounded-2xl bg-cosmic-cyan/20 text-cosmic-cyan flex items-center justify-center group-hover:scale-110 transition-transform">
              <Calendar className="w-5 h-5" />
            </div>
            <h3 className="text-base font-bold text-white group-hover:text-cosmic-cyan transition-colors">
              Submit My Availability
            </h3>
            <p className="text-xs text-slate-400">
              Paint your free time slots on the interactive drag-and-drop grid.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-white/5 text-xs text-cosmic-cyan font-semibold flex items-center space-x-1">
            <span>Paint Free Slots</span>
            <span>→</span>
          </div>
        </Link>

        {/* RSVP List & Waitlist */}
        <Link
          to={`/events/${event.id}/rsvps`}
          className="glass-panel p-6 rounded-3xl border border-white/10 hover:border-cosmic-pink/50 transition-all flex flex-col justify-between group"
        >
          <div className="space-y-3">
            <div className="w-10 h-10 rounded-2xl bg-cosmic-pink/20 text-cosmic-pink flex items-center justify-center group-hover:scale-110 transition-transform">
              <Users className="w-5 h-5" />
            </div>
            <h3 className="text-base font-bold text-white group-hover:text-cosmic-pink transition-colors">
              RSVP List & Waitlist
            </h3>
            <p className="text-xs text-slate-400">
              Monitor going/maybe/declined responses, view FIFO waitlist, and export CSV.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-white/5 text-xs text-cosmic-pink font-semibold flex items-center space-x-1">
            <span>View Attendance</span>
            <span>→</span>
          </div>
        </Link>

        {/* Discussion */}
        <Link
          to={`/events/${event.id}/discussion`}
          className="glass-panel p-6 rounded-3xl border border-white/10 hover:border-white/30 transition-all flex flex-col justify-between group"
        >
          <div className="space-y-3">
            <div className="w-10 h-10 rounded-2xl bg-indigo-500/20 text-indigo-400 flex items-center justify-center group-hover:scale-110 transition-transform">
              <MessageSquare className="w-5 h-5" />
            </div>
            <h3 className="text-base font-bold text-white group-hover:text-indigo-300 transition-colors">
              Discussion & Inquiries
            </h3>
            <p className="text-xs text-slate-400">
              Public inquiries, questions, and host responses for attendees.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-white/5 text-xs text-indigo-300 font-semibold flex items-center space-x-1">
            <span>Join Discussion</span>
            <span>→</span>
          </div>
        </Link>

        {/* Share & Expiry */}
        <Link
          to={`/events/${event.id}/share`}
          className="glass-panel p-6 rounded-3xl border border-white/10 hover:border-white/30 transition-all flex flex-col justify-between group"
        >
          <div className="space-y-3">
            <div className="w-10 h-10 rounded-2xl bg-white/10 text-white flex items-center justify-center group-hover:scale-110 transition-transform">
              <Share2 className="w-5 h-5" />
            </div>
            <h3 className="text-base font-bold text-white group-hover:text-white transition-colors">
              Share & Expiry Link
            </h3>
            <p className="text-xs text-slate-400">
              Copy shareable link, rotate token if compromised, or modify expiry date.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-white/5 text-xs text-slate-300 font-semibold flex items-center space-x-1">
            <span>Configure Link</span>
            <span>→</span>
          </div>
        </Link>

        {/* Recurrence */}
        <Link
          to={`/events/${event.id}/recurrence`}
          className="glass-panel p-6 rounded-3xl border border-white/10 hover:border-white/30 transition-all flex flex-col justify-between group"
        >
          <div className="space-y-3">
            <div className="w-10 h-10 rounded-2xl bg-white/10 text-white flex items-center justify-center group-hover:scale-110 transition-transform">
              <Repeat className="w-5 h-5" />
            </div>
            <h3 className="text-base font-bold text-white group-hover:text-white transition-colors">
              Recurring Orbit Series
            </h3>
            <p className="text-xs text-slate-400">
              Configure weekly or biweekly repeats with calendar recurrence preview.
            </p>
          </div>
          <div className="mt-4 pt-3 border-t border-white/5 text-xs text-slate-300 font-semibold flex items-center space-x-1">
            <span>Manage Recurrence</span>
            <span>→</span>
          </div>
        </Link>
      </div>

      {/* Modals */}
      {/* Cancel Confirmation Modal (UC-4) */}
      <Modal isOpen={isCancelModalOpen} onClose={() => setIsCancelModalOpen(false)} title="Cancel Event">
        <div className="space-y-4">
          <p className="text-xs text-slate-300">
            Are you sure you want to cancel this event? An alert will be sent to all participants, and the
            event status will be marked as canceled.
          </p>
          <div className="flex justify-end space-x-2 pt-2">
            <button
              onClick={() => setIsCancelModalOpen(false)}
              className="px-4 py-2 rounded-xl text-xs text-slate-300 hover:bg-white/5 border border-white/10"
            >
              Keep Event
            </button>
            <button
              onClick={handleCancelEvent}
              className="px-4 py-2 rounded-xl text-xs font-bold bg-red-500 hover:bg-red-600 text-white shadow-lg"
            >
              Confirm Cancellation
            </button>
          </div>
        </div>
      </Modal>

      {/* Delete Permanently Modal */}
      <Modal isOpen={isDeleteModalOpen} onClose={() => setIsDeleteModalOpen(false)} title="Delete Event Permanently">
        <div className="space-y-4">
          <p className="text-xs text-red-300">
            Warning: This action cannot be undone. All responses, heatmap data, comments, and shareable links
            will be permanently removed.
          </p>
          <div className="flex justify-end space-x-2 pt-2">
            <button
              onClick={() => setIsDeleteModalOpen(false)}
              className="px-4 py-2 rounded-xl text-xs text-slate-300 hover:bg-white/5 border border-white/10"
            >
              Cancel
            </button>
            <button
              onClick={handleDeleteEvent}
              className="px-4 py-2 rounded-xl text-xs font-bold bg-red-600 hover:bg-red-700 text-white shadow-lg"
            >
              Permanently Delete
            </button>
          </div>
        </div>
      </Modal>

      {/* Co-Host Modal (UC-12) */}
      <Modal isOpen={isCohostModalOpen} onClose={() => setIsCohostModalOpen(false)} title="Assign Co-Host">
        <form onSubmit={handleAddCohost} className="space-y-4">
          <p className="text-xs text-slate-400">
            Co-hosts can edit the event, finalize times, and reply to comments, but cannot permanently delete the event.
          </p>
          <div>
            <label className="block text-xs font-semibold text-slate-300 mb-1.5">
              User Phone Number or Full Name
            </label>
            <input
              type="text"
              required
              aria-label="User phone number or full name to add as co-host"
              value={cohostInput}
              onChange={(e) => setCohostInput(e.target.value)}
              placeholder="e.g. +19725550100 or Aaron Hines"
              className="w-full px-4 py-2 rounded-xl bg-white/5 border border-white/10 text-white text-xs"
            />
          </div>
          <div className="flex justify-end space-x-2 pt-2">
            <button
              type="button"
              onClick={() => setIsCohostModalOpen(false)}
              className="px-4 py-2 rounded-xl text-xs text-slate-400 hover:bg-white/5"
            >
              Close
            </button>
            <button
              type="submit"
              className="px-4 py-2 rounded-xl text-xs font-bold bg-white text-black hover:bg-zinc-200 transition-colors cursor-pointer shadow-sm"
            >
              Add Co-Host
            </button>
          </div>
        </form>
      </Modal>

      {/* Change History Modal (UC-5 audit) */}
      <ChangeHistoryModal
        isOpen={isHistoryModalOpen}
        onClose={() => setIsHistoryModalOpen(false)}
        eventId={event.id}
      />
    </div>
  );
};
