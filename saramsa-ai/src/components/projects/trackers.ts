import type { WorkProvider } from '@/lib/providers';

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
