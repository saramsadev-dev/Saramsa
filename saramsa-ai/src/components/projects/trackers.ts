import type { WorkProvider } from '@/lib/providers';
import type { ProjectExternalLink } from '@/types/api';

export interface Tracker {
  name: string;
  logo: string;
  /** Keeps a white mark visible on a light background. */
  logoClass?: string;
}

export const TRACKER_ORDER: WorkProvider[] = ['jira', 'azure', 'asana', 'linear'];

export const TRACKERS: Record<WorkProvider, Tracker> = {
  jira: { name: 'Jira', logo: '/integrations/jira.svg' },
  azure: { name: 'Azure DevOps', logo: '/integrations/azure-devops.svg' },
  asana: { name: 'Asana', logo: '/integrations/asana.svg' },
  linear: { name: 'Linear', logo: '/integrations/linear.svg', logoClass: 'invert dark:invert-0' },
};

export const isTracker = (provider: string): provider is WorkProvider =>
  (TRACKER_ORDER as string[]).includes(provider);

export type TrackerLink = ProjectExternalLink & { provider: WorkProvider };

/**
 * The project's work item tool link: the first external link whose provider is a tracker
 * (Jira, Azure DevOps, Asana, Linear). Use this rather than `externalLinks[0]`, which may be
 * another kind of link.
 */
export function findTrackerLink(links: readonly ProjectExternalLink[] | null | undefined): TrackerLink | null {
  return (links?.find((l) => isTracker(l.provider)) as TrackerLink | undefined) ?? null;
}
