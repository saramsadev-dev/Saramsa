/**
 * Billing: Stripe subscription, billing portal and usage of the active
 * workspace (sent as X-Workspace-Id by apiRequest).
 */

import { apiRequest, getApiErrorMessage } from './apiRequest';
import { endpoints } from './endpoints';
import type { Subscription, UsageSummary } from '@/types/api';

export type { Subscription, UsageSummary };

export async function getStripeSubscriptionStatus(): Promise<Subscription> {
  try {
    const response = await apiRequest('get', endpoints.billing.subscription());
    return response.data as Subscription;
  } catch (error) {
    throw new Error(getApiErrorMessage(error, 'Failed to load subscription status'));
  }
}

/** Start a Stripe Checkout session (owner/admin). Returns the URL to redirect to. */
export async function createStripeCheckoutSession(): Promise<{ checkoutUrl: string }> {
  try {
    const response = await apiRequest('post', endpoints.billing.checkoutSessions());
    const checkoutUrl = response.data?.checkoutUrl;
    if (!checkoutUrl) {
      throw new Error('No checkout URL returned from server');
    }
    return { checkoutUrl };
  } catch (error) {
    throw new Error(getApiErrorMessage(error, 'Failed to start checkout'));
  }
}

/** Open the Stripe Billing Portal (owner/admin). Returns the URL to redirect to. */
export async function createStripeBillingPortalSession(): Promise<{ portalUrl: string }> {
  try {
    const response = await apiRequest('post', endpoints.billing.portalSessions());
    const portalUrl = response.data?.portalUrl;
    if (!portalUrl) {
      throw new Error('No portal URL returned from server');
    }
    return { portalUrl };
  } catch (error) {
    throw new Error(getApiErrorMessage(error, 'Failed to open billing portal'));
  }
}

/** This month's usage and limits of the active workspace. */
export async function getUsage(): Promise<UsageSummary> {
  try {
    const response = await apiRequest('get', endpoints.billing.usage());
    return response.data as UsageSummary;
  } catch (error) {
    throw new Error(getApiErrorMessage(error, 'Failed to load usage data'));
  }
}

/** Cancel at the end of the current billing period. */
export async function cancelSubscription(): Promise<Subscription> {
  try {
    const response = await apiRequest('post', endpoints.billing.cancelSubscription());
    return response.data as Subscription;
  } catch (error) {
    throw new Error(getApiErrorMessage(error, 'Failed to cancel subscription'));
  }
}

/** Undo a pending cancellation. */
export async function resumeSubscription(): Promise<Subscription> {
  try {
    const response = await apiRequest('post', endpoints.billing.resumeSubscription());
    return response.data as Subscription;
  } catch (error) {
    throw new Error(getApiErrorMessage(error, 'Failed to resume subscription'));
  }
}
