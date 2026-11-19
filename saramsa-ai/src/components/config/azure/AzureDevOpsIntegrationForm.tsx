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
import { DevOpsFormPanel } from './DevOpsFormPanel';
import { getApiErrorMessage } from '@/lib/apiRequest';
import type { ExternalProject } from '@/types/api';

type AzureDevOpsProject = ExternalProject;

interface AzureDevOpsIntegrationFormProps {
  onContinue: (projectId: string) => void;
  onBack: () => void;
  targetProjectId?: string;
}

export function AzureDevOpsIntegrationForm({ onContinue, onBack, targetProjectId }: AzureDevOpsIntegrationFormProps) {
  const dispatch = useDispatch<AppDispatch>();
  const { accounts } = useSelector((state: RootState) => state.integrations);
  const { projects: saramsaProjects } = useSelector((state: RootState) => state.projects);

  const [orgName, setOrgName] = useState("");
  const [pat, setPat] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const [error, setError] = useState<string>("");
  const [projects, setProjects] = useState<AzureDevOpsProject[]>([]);
  const [selectedProject, setSelectedProject] = useState<string>("");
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
      if (link.provider === 'azure') {
        linkedProjects[link.externalId] = { id: project.id, name: project.name };
      }
    });
  });

  useEffect(() => {
    dispatch(fetchProjects());
  }, [dispatch]);

  useEffect(() => {
    const azureAccount = accounts.find(acc => acc.provider === 'azure');
    if (azureAccount) {
      setIsExistingIntegration(true);
      setOrgName(azureAccount.config?.organization || '');
      fetchProjectsForExistingIntegration(azureAccount);
    }
  }, [accounts]);

  const fetchProjectsForExistingIntegration = async (azureAccount: IntegrationAccount) => {
    setIsLoading(true);
    setError("");

    try {
      setProjects(await listExternalProjects(azureAccount.id));
    } catch (error) {
      setError(getApiErrorMessage(error, 'Failed to load Azure DevOps projects.'));
    } finally {
      setIsLoading(false);
    }
  };

  const handleProjectSelect = (projectId: string) => {
    setSelectedProject(projectId);
  };

  const handleContinue = async () => {
    if (!selectedProject) {
      setError("Please select a project to continue");
      return;
    }

    const selectedProjectData = projects.find(p => p.id === selectedProject);
    if (selectedProjectData) {
    }

    setIsCreatingProject(true);
    setError("");

    try {
      await handlePersistProject();
    } catch (persistError) {
      console.error('Azure DevOps project persistence failed:', persistError);
    } finally {
      setIsCreatingProject(false);
    }
  };

  // Connect first (the backend checks the credentials and stores them); the
  // accounts effect above then lists the projects through the new account.
  const handleFetchProjects = async () => {
    if (!orgName.trim() || !pat.trim()) {
      setError("Please provide both organization name and personal access token");
      return;
    }

    setIsLoading(true);
    setError("");

    try {
      await dispatch(createIntegrationAccount({
        provider: 'azure',
        organization: orgName.trim(),
        token: pat.trim(),
      })).unwrap();
      setPat("");
    } catch (error) {
      setError(typeof error === 'string' ? error : getApiErrorMessage(error, 'Failed to connect to Azure DevOps. Please check your credentials.'));
      setIsLoading(false);
    }
  };

  const handlePersistProject = async () => {
    if (!selectedProject) return;
    const selectedProjectData = projects.find(p => p.id === selectedProject);
    try {
      const azureAccount = accounts.find(acc => acc.provider === 'azure');
      if (!azureAccount) throw new Error('Azure integration not found');

      const azureExternalLink = {
        provider: 'azure' as const,
        integrationAccountId: azureAccount.id,
        externalId: selectedProject,
        url: selectedProjectData?.url || `https://dev.azure.com/${orgName}/${selectedProjectData?.name}`,
      };

      if (currentSaramsaProject && normalizedTargetProjectId) {
        const nextExternalLinks = [
          ...(currentSaramsaProject.externalLinks || []).filter(link => link.provider !== 'azure'),
          azureExternalLink,
        ];

        await dispatch(updateProject({
          id: normalizedTargetProjectId,
          externalLinks: nextExternalLinks,
        })).unwrap();
        await dispatch(fetchProjects());

        onContinue(normalizedTargetProjectId);
        return;
      }

      const projectData = {
        name: selectedProjectData?.name || 'Azure DevOps Project',
        description: `Imported from Azure DevOps: ${orgName}`,
        externalLinks: [azureExternalLink]
      };

      const result = await dispatch(createProject(projectData)).unwrap();
      onContinue(result.id);
    } catch (e) {
      setError(typeof e === 'string' ? e : e instanceof Error ? e.message : 'Failed to create project');
      throw e;
    }
  };

  return (
    <DevOpsFormPanel
      orgName={orgName}
      onOrgNameChange={setOrgName}
      pat={pat}
      onPatChange={setPat}
      onFetchProjects={handleFetchProjects}
      isLoading={isLoading}
      isCreatingProject={isCreatingProject}
      error={error}
      projects={projects}
      selectedProject={selectedProject}
      onProjectSelect={handleProjectSelect}
      onContinue={handleContinue}
      onBack={onBack}
      isExistingIntegration={isExistingIntegration}
      linkedProjects={linkedProjects}
    />
  );
}

