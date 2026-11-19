'use client';

import { useState, useEffect } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import type { AppDispatch, RootState } from "@/store/store";
import { fetchProjects, createProject, updateProject } from "@/store/features/projects/projectsSlice";
import {
  createIntegrationAccount,
  listExternalProjects,
  type IntegrationAccount,
} from "@/store/features/integrations/integrationsSlice";
import { JiraFormPanel } from './JiraFormPanel';
import { getApiErrorMessage } from '@/lib/apiRequest';
import type { ExternalProject } from '@/types/api';

interface JiraIntegrationFormProps {
  onContinue: (projectId: string) => void;
  onBack: () => void;
  targetProjectId?: string;
}

export function JiraIntegrationForm({ onContinue, onBack, targetProjectId }: JiraIntegrationFormProps) {
  const dispatch = useDispatch<AppDispatch>();
  const { accounts } = useSelector((state: RootState) => state.integrations);
  const { projects: saramsaProjects } = useSelector((state: RootState) => state.projects);

  const [config, setConfig] = useState({
    email: '',
    apiToken: '',
    domain: '',
    projectKey: ''
  });
  const [isLoading, setIsLoading] = useState(false);
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const [validationStatus, setValidationStatus] = useState<'idle' | 'loading' | 'success' | 'error'>('idle');
  const [errorMessage, setErrorMessage] = useState('');
  const [projects, setProjects] = useState<ExternalProject[]>([]);
  const [selectedProject, setSelectedProject] = useState('');
  const [isExistingIntegration, setIsExistingIntegration] = useState(false);

  const normalizedTargetProjectId = targetProjectId?.startsWith('project_')
    ? targetProjectId.replace('project_', '')
    : targetProjectId;
  const currentSaramsaProject = normalizedTargetProjectId
    ? saramsaProjects?.find(project => project.id === normalizedTargetProjectId)
    : null;

  const linkedProjects: { [key: string]: { id: string; name: string } } = {};
  saramsaProjects?.forEach(project => {
    project.externalLinks?.forEach(link => {
      if (link.provider === 'jira') {
        linkedProjects[link.externalId] = { id: project.id, name: project.name };
      }
    });
  });

  useEffect(() => {
    dispatch(fetchProjects());
  }, [dispatch]);

  useEffect(() => {
    const jiraAccount = accounts.find(acc => acc.provider === 'jira');
    if (jiraAccount) {
      setIsExistingIntegration(true);
      setConfig(prev => ({
        ...prev,
        domain: jiraAccount.config?.domain || '',
        email: jiraAccount.config?.email || ''
      }));
      fetchProjectsForExistingIntegration(jiraAccount);
    }
  }, [accounts]);

  const fetchProjectsForExistingIntegration = async (jiraAccount: IntegrationAccount) => {
    setIsLoading(true);
    setErrorMessage('');
    setValidationStatus('loading');

    try {
      setProjects(await listExternalProjects(jiraAccount.id));
      setValidationStatus('success');
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, 'Failed to load Jira projects.'));
      setValidationStatus('error');
    } finally {
      setIsLoading(false);
    }
  };

  const handleConfigChange = (field: string, value: string) => {
    setConfig(prev => ({ ...prev, [field]: value }));
    setValidationStatus('idle');
    setErrorMessage('');
  };

  const handleValidateConfig = async () => {
    if (!config.email || !config.apiToken || !config.domain) {
      setErrorMessage('Please fill in all required fields');
      setValidationStatus('error');
      return;
    }

    setIsLoading(true);
    setErrorMessage('');
    setValidationStatus('loading');

    // Connect first (the backend checks the credentials and stores them); the
    // accounts effect above then lists the projects through the new account.
    try {
      await dispatch(createIntegrationAccount({
        provider: 'jira',
        domain: config.domain.trim(),
        email: config.email.trim(),
        token: config.apiToken.trim(),
      })).unwrap();
      setConfig(prev => ({ ...prev, apiToken: '' }));
    } catch (error) {
      setErrorMessage(typeof error === 'string' ? error : getApiErrorMessage(error, 'Failed to connect to Jira. Please check your credentials.'));
      setValidationStatus('error');
      setIsLoading(false);
    }
  };

  const handleProjectSelect = (projectId: string) => {
    setSelectedProject(projectId);
    const selectedProjectData = projects.find(p => p.id === projectId);
    if (selectedProjectData) {
      setConfig(prev => ({ ...prev, projectKey: selectedProjectData.key ?? '' }));
    }
  };

  const handleContinue = async () => {
    if (!selectedProject) {
      setErrorMessage('Please select a project to continue');
      return;
    }

    const selectedProjectData = projects.find(p => p.id === selectedProject);

    setIsCreatingProject(true);
    setErrorMessage("");

    try {
      const jiraAccount = accounts.find(acc => acc.provider === 'jira');
      if (!jiraAccount) throw new Error('Jira integration not found');
      const domain = jiraAccount.config?.domain || config.domain;

      const jiraExternalLink = {
        provider: 'jira' as const,
        integrationAccountId: jiraAccount.id,
        externalId: selectedProject,
        externalKey: selectedProjectData?.key,
        url: selectedProjectData?.url || `https://${domain}/browse/${selectedProjectData?.key}`,
      };

      if (currentSaramsaProject && normalizedTargetProjectId) {
        const nextExternalLinks = [
          ...(currentSaramsaProject.externalLinks || []).filter(link => link.provider !== 'jira'),
          jiraExternalLink,
        ];

        await dispatch(updateProject({
          id: normalizedTargetProjectId,
          externalLinks: nextExternalLinks,
        })).unwrap();
        await dispatch(fetchProjects());

        onContinue(normalizedTargetProjectId);
        return;
      }

      // Already linked to a Saramsa project in this workspace: open it.
      const alreadyLinked = linkedProjects[selectedProject];
      if (alreadyLinked) {
        onContinue(alreadyLinked.id);
        return;
      }

      try {
        const result = await dispatch(createProject({
          name: selectedProjectData?.name || 'Jira Project',
          description: `Imported from Jira: ${domain}`,
          externalLinks: [jiraExternalLink],
        })).unwrap();
        onContinue(result.id);
      } catch (createError) {
        // 409 conflict: linked meanwhile; resolve it from the fresh list.
        const fresh = await dispatch(fetchProjects()).unwrap();
        const existing = fresh.find(p =>
          p.externalLinks.some(l => l.provider === 'jira' && l.externalId === selectedProject)
        );
        if (!existing) throw createError;
        onContinue(existing.id);
      }
    } catch (e) {
      setErrorMessage(typeof e === 'string' ? e : e instanceof Error ? e.message : 'Failed to create project');
      setValidationStatus('error');
    } finally {
      setIsCreatingProject(false);
    }
  };

  return (
    <JiraFormPanel
      config={config}
      onConfigChange={handleConfigChange}
      onValidateConfiguration={handleValidateConfig}
      isLoading={isLoading}
      isCreatingProject={isCreatingProject}
      error={errorMessage}
      projects={projects}
      selectedProject={selectedProject}
      onProjectSelect={handleProjectSelect}
      onContinue={handleContinue}
      onBack={onBack}
      validationStatus={validationStatus}
      isExistingIntegration={isExistingIntegration}
      linkedProjects={linkedProjects}
    />
  );
}

