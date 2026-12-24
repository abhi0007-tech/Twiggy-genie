import { useRef, useState } from 'react'
import { useAuth } from '../auth/context.js'
import CartPanel from '../cart/CartPanel.jsx'
import { useCart } from '../cart/context.js'
import CartProvider from '../cart/CartProvider.jsx'
import { PageError, PageLoading } from '../components/PageStates.jsx'
import useProfileData from '../profile/useProfileData.js'
import Composer from './Composer.jsx'
import EmptyChat from './EmptyChat.jsx'
import WorkspaceHeader from './WorkspaceHeader.jsx'

function Workspace({ profile, addresses }) {
  const cart = useCart()
  const [draft, setDraft] = useState('')
  const composer = useRef(null)
  // The backend uses the cart's address; before a cart exists, the earliest saved one.
  const address = addresses.find((item) => item.id === cart.cart?.address_id) ?? addresses[0] ?? null

  function pickStarter(text) {
    setDraft(text)
    composer.current?.focus()
  }

  return (
    <div className="flex h-dvh flex-col">
      <WorkspaceHeader address={address} onNewChat={() => setDraft('')} newChatDisabled={draft === ''} />
      <div className="grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)_auto] lg:grid-cols-[minmax(0,65fr)_minmax(340px,35fr)] lg:grid-rows-1">
        <main className="flex min-h-0 flex-col" aria-label="Chat with Genie">
          <div className="min-h-0 flex-1 overflow-y-auto">
            <EmptyChat profile={profile} onStarter={pickStarter} />
          </div>
          <Composer ref={composer} value={draft} onChange={setDraft} note="Sending messages to Genie is connected in the next step." />
        </main>
        <div className="flex max-h-[45dvh] min-h-0 border-t border-line lg:max-h-none lg:border-t-0 [&>aside]:flex-1">
          <CartPanel profile={profile} />
        </div>
      </div>
    </div>
  )
}

export default function WorkspacePage() {
  const { token } = useAuth()
  const data = useProfileData(token)
  if (data.status === 'loading') return <PageLoading label="Loading your workspace" />
  if (data.status === 'error') return <PageError title="Couldn't load your workspace" error={data.error} onRetry={data.reload} />
  return (
    <CartProvider>
      <Workspace profile={data.profile} addresses={data.addresses} />
    </CartProvider>
  )
}
