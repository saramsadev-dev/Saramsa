"use client";

import { useEffect, useState, useMemo, useRef } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useDispatch, useSelector } from "react-redux";
import type { AppDispatch, RootState } from "@/store/store";
import {
  fetchProjects,
  setCurrentProject,
  type Project,
} from "@/store/features/projects/projectsSlice";
import { clearAnalysisData } from "@/store/features/analysis/analysisSlice";
import { clearCurrentProjectUserStories } from "@/store/features/userStories/userStoriesSlice";
import { DashboardComponent } from "@/components/ui/dashboard/Dashboard";
import { parseScopeParam, parseTabParam } from "@/components/ui/dashboard/dashboardTabs";
import { isLegacyProjectSegment, resolveLegacyProjectSegment } from "@/lib/projectRoutes";
import { ArrowLeft, AlertCircle, Loader2 } from 'lucide-react';
import { Button } from "@/components/ui/button";

export default function ProjectDashboardPage() {
  const params = useParams();
  const router = useRouter();
  const searchParams = useSearchParams();
  const dispatch = useDispatch<AppDispatch>();

  const { projects, loading: projectsLoading } = useSelector(
    (state: RootState) => state.projects
  );

  const [projectId, setProjectId] = useState<string | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [decryptionError, setDecryptionError] = useState<string | null>(null);
  const [isInitialized, setIsInitialized] = useState(false);

  // Refs to prevent duplicate operations
  const initializedProjectRef = useRef<string | null>(null);
  const hasFetchedProjectsRef = useRef(false);

  // The route segment is the project UUID. Old bookmarks carry an id from the
  // retired encrypted-URL scheme: decode it and replace the URL with the
  // canonical one, keeping the query string.
  useEffect(() => {
    const raw = params.id as string;
    if (!raw) {
      setDecryptionError("No project ID provided");
      return;
    }
    let segment = raw;
    try {
      segment = decodeURIComponent(raw);
    } catch {
      // Keep the raw segment when it isn't valid percent-encoding.
    }

    if (!isLegacyProjectSegment(segment)) {
      setProjectId(segment);
      setDecryptionError(null);
      return;
    }

    let cancelled = false;
    resolveLegacyProjectSegment(segment).then((id) => {
      if (cancelled) return;
      if (!id) {
        setDecryptionError("Invalid project ID");
        return;
      }
      const query = searchParams.toString();
      router.replace(`/projects/${encodeURIComponent(id)}/dashboard/${query ? `?${query}` : ""}`);
    });
    return () => {
      cancelled = true;
    };
    // searchParams is only read when redirecting; the route segment drives this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.id, router]);

  // Fetch projects if not already loaded
  useEffect(() => {
    // Only fetch once
    if (hasFetchedProjectsRef.current) return;
    if (projects.length > 0) return; // Already have projects
    if (projectsLoading) return; // Already loading

    hasFetchedProjectsRef.current = true;
    dispatch(fetchProjects());
  }, [dispatch, projects.length, projectsLoading]);

  // Find and set the current project
  useEffect(() => {
    if (!projectId) return;

    // Prevent re-initialization if already initialized for this project
    if (initializedProjectRef.current === projectId) return;

    // If no projects loaded yet, wait for them
    if (projects.length === 0 && projectsLoading) return;

    const foundProject = projects.find((p) => p.id === projectId);

    if (foundProject) {
      setProject(foundProject);
      dispatch(setCurrentProject(foundProject));

      // Store in localStorage for compatibility with existing components
      if (typeof window !== "undefined") {
        localStorage.setItem("project_id", projectId);
        if (foundProject.name) {
          localStorage.setItem("selected_project_name", foundProject.name);
        }
      }

      // Clear previous analysis data when switching projects
      dispatch(clearAnalysisData());
      dispatch(clearCurrentProjectUserStories());

      initializedProjectRef.current = projectId;
      setIsInitialized(true);
    } else if (!projectsLoading) {
      // Project not found after projects are loaded
      // Try to refetch projects once in case it's a newly created project
      if (!hasFetchedProjectsRef.current) {
        hasFetchedProjectsRef.current = true;
        dispatch(fetchProjects());
      } else {
        setDecryptionError("Project not found");
      }
    }
  }, [projectId, projects, dispatch, projectsLoading]);

  // Enhanced DashboardComponent with project selection handling
  const EnhancedDashboard = useMemo(() => {
    if (!project || !isInitialized) return null;
    const selectedAnalysisId = searchParams.get("analysisId");
    // Read once, on mount: the dashboard keeps `?tab=` in sync from then on. Old tab names
    // (`overview`, `work`) map to Insights / User stories.
    const initialTab = parseTabParam(searchParams.get("tab"));
    const initialScope = parseScopeParam(searchParams.get("scope"));
    const initialWorkItemId = searchParams.get("workItemId");

    return (
      <DashboardComponent
        initialProjectId={project.id}
        initialSelectedAnalysisId={selectedAnalysisId}
        initialTab={initialTab}
        initialScope={initialScope}
        initialWorkItemId={initialWorkItemId}
      />
    );
  }, [project, isInitialized, searchParams]);

  // Error state. Checked before the loader: a link that can't be resolved
  // never initializes, so the loader would spin forever.
  if (decryptionError) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center">
        <div className="max-w-md mx-auto text-center">
          <AlertCircle className="w-16 h-16 text-red-500 mx-auto mb-6" />
          <h1 className="text-2xl font-bold text-foreground mb-4">
            Project Not Found
          </h1>
          <p className="text-muted-foreground mb-8">
            {decryptionError === "Invalid project ID"
              ? "The project link appears to be invalid or corrupted."
              : decryptionError === "Project not found"
              ? "This project may have been deleted or you may not have access to it."
              : decryptionError}
          </p>
          <div className="flex justify-center">
            <Button
              onClick={() => router.push("/projects/")}
              variant="saramsa"
              className="px-6 py-3"
            >
              <ArrowLeft className="w-5 h-5" />
              Back to Projects
            </Button>
          </div>
        </div>
      </div>
    );
  }

  // Loading state - only show full screen loader for initial project loading
  // Analysis loading is handled within the Dashboard component itself
  if ((projectsLoading && projects.length === 0) || !isInitialized) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center">
        <div className="text-center">
          <Loader2 className="w-8 h-8 animate-spin text-saramsa-brand mx-auto mb-4" />
          <p className="text-muted-foreground">
            {projectsLoading ? "Loading projects..." : "Initializing dashboard..."}
          </p>
        </div>
      </div>
    );
  }

  // Project not found (but no decryption error)
  if (!project) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center">
        <div className="max-w-md mx-auto text-center">
          <AlertCircle className="w-16 h-16 text-yellow-500 mx-auto mb-6" />
          <h1 className="text-2xl font-bold text-foreground mb-4">
            Project Not Found
          </h1>
          <p className="text-muted-foreground mb-8">
            The requested project could not be found. It may have been deleted
            or you may not have access to it.
          </p>
          <Button
            onClick={() => router.push("/projects/")}
            variant="saramsa"
            className="px-6 py-3 mx-auto"
          >
            <ArrowLeft className="w-5 h-5" />
            Back to Projects
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="h-full overflow-hidden bg-background">
      {/* Dashboard Content */}
      {EnhancedDashboard}
    </div>
  );
}

