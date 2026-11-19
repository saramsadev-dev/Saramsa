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
import { LinearFormPanel } from './LinearFormPanel';
import { getApiErrorMessage } from '@/lib/apiRequest';
import type { ExternalProject } from '@/types/api';

interface LinearIntegrationFormProps {
  onContinue: (projectId: string) => void;
  onBack: () => void;
  targetProjectId?: string;
}

export function LinearIntegrationForm({ onContinue, onBack, targetProjectId }: LinearIntegrationFormProps) {
  const dispatch = useDispatch<AppDispatch>();
  const { accounts } = useSelector((state: RootState) => state.integrations);
  const { projects: saramsaProjects } = useSelector((state: RootState) => state.projects);

  const [config, setConfig] = useState({
    apiKey: '',
    teamId: '',
    teamKey: '',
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
      if (link.provider === 'linear') {
        linkedProjects[link.externalId] = { id: project.id, name: project.name };
      }
    });
  });

  useEffect(() => {
    dispatch(fetchProjects());
  }, [dispatch]);

  useEffect(() => {
    const linearAccount = accounts.find(acc => acc.provider === 'linear');
    if (linearAccount) {
      setIsExistingIntegration(true);
      fetchProjectsForExistingIntegration(linearAccount);
    }
  }, [accounts]);

  const fetchProjectsForExistingIntegration = async (linearAccount: IntegrationAccount) => {
    setIsLoading(true);
    setErrorMessage('');
    setValidationStatus('loading');

    try {
      setProjects(await listExternalProjects(linearAccount.id));
      setValidationStatus('success');
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, 'Failed to load Linear teams.'));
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
    if (!config.apiKey) {
      setErrorMessage('Please enter your Linear API key');
      setValidationStatus('error');
      return;
    }

    setIsLoading(true);
    setErrorMessage('');
    setValidationStatus('loading');

    // Connect first (the backend checks the key and stores it); the accounts
    // effect above then lists the teams through the new account.
    try {
      await dispatch(createIntegrationAccount({
        provider: 'linear',
        token: config.apiKey.trim(),
      })).unwrap();
      setConfig(prev => ({ ...prev, apiKey: '' }));
    } catch (error) {
      setErrorMessage(typeof error === 'string' ? error : getApiErrorMessage(error, 'Failed to connect to Linear. Please check your API key.'));
      setValidationStatus('error');
      setIsLoading(false);
    }
  };

  const handleProjectSelect = (projectId: string) => {
    setSelectedProject(projectId);
    const selectedProjectData = projects.find(p => p.id === projectId);
    if (selectedProjectData) {
      setConfig(prev => ({ ...prev, teamId: projectId, teamKey: selectedProjectData.key ?? '' }));
    }
  };

  const handleContinue = async () => {
    if (!selectedProject) {
      setErrorMessage('Please select a team to continue');
      return;
    }

    const selectedProjectData = projects.find(p => p.id === selectedProject);

    setIsCreatingProject(true);
    setErrorMessage("");

    try {
      const linearAccount = accounts.find(acc => acc.provider === 'linear');
      if (!linearAccount) throw new Error('Linear integration not found');

      // The backend builds https://linear.app/<urlKey>/team/<key>; fall back
      // to the workspace landing, never the short form (it 404s).
      const teamUrl = selectedProjectData?.url || 'https://linear.app/';

      const linearExternalLink = {
        provider: 'linear' as const,
        integrationAccountId: linearAccount.id,
        externalId: selectedProject,
        externalKey: selectedProjectData?.key,
        url: teamUrl,
      };

      if (currentSaramsaProject && normalizedTargetProjectId) {
        const nextExternalLinks = [
          ...(currentSaramsaProject.externalLinks || []).filter(link => link.provider !== 'linear'),
          linearExternalLink,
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
          name: selectedProjectData?.name || 'Linear Team',
          description: `Imported from Linear team ${selectedProjectData?.key || selectedProject}`,
          externalLinks: [linearExternalLink],
        })).unwrap();
        onContinue(result.id);
      } catch (createError) {
        // 409 conflict: linked meanwhile; resolve it from the fresh list.
        const fresh = await dispatch(fetchProjects()).unwrap();
        const existing = fresh.find(p =>
          p.externalLinks.some(l => l.provider === 'linear' && l.externalId === selectedProject)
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
    <LinearFormPanel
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
