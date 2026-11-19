import { Inter } from 'next/font/google';
import { IntegrationSetup } from '@/components/config/IntegrationSetup';

const inter = Inter({ subsets: ['latin'], weight: ['400', '500', '600'] });

export default function ConfigPage() {
  return (
    <div className={`${inter.className} h-full overflow-y-auto overflow-x-hidden bg-background`}>
      <IntegrationSetup />
    </div>
  );
}
