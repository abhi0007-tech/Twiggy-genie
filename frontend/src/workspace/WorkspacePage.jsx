import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth/context.js'
import CartPanel from '../cart/CartPanel.jsx'
import { useCart } from '../cart/context.js'
import CartProvider from '../cart/CartProvider.jsx'
import GroupProvider from '../groups/GroupProvider.jsx'
import GroupSection from '../groups/GroupSection.jsx'
import { requestLimits } from '../cart/limits.js'
import ChatThread from '../chat/ChatThread.jsx'
import NewChatDialog from '../chat/NewChatDialog.jsx'
import useChat from '../chat/useChat.js'
import TrackingPanel, { OrderAnnouncer, OrderDoneBanner } from '../orders/TrackingPanel.jsx'
import { isTerminal } from '../orders/tracking.js'
import useOrderTracking from '../orders/useOrderTracking.js'
import { PageError, PageLoading } from '../components/PageStates.jsx'
import BottomSheet from '../components/ui/BottomSheet.jsx'
import useMediaQuery from '../hooks/useMediaQuery.js'
import usePageTitle from '../hooks/usePageTitle.js'
import useProfileData from '../profile/useProfileData.js'
import SearchView from '../search/SearchView.jsx'
import Composer from './Composer.jsx'
import EmptyChat from './EmptyChat.jsx'
import WorkspaceHeader from './WorkspaceHeader.jsx'
import { PHONE_QUERY, sheetButton } from './mobile.js'

function Workspace({ profile, addresses }) {
  const cart = useCart()
  // The backend uses the cart's address; before a cart exists, the earliest saved one.
  // Chat sends this same address with every turn.
  const address = addresses.find((item) => item.id === cart.cart?.address_id) ?? addresses[0] ?? null
  const chat = useChat({ addressId: address?.id ?? null })
  const tracking = useOrderTracking({ placed: chat.placedOrder })
  // An order on its way replaces the cart; once delivered or cancelled the cart is back.
  const tracked = tracking.order
  const onItsWay = tracked !== null && !isTerminal(tracked.status)
  const [draft, setDraft] = useState('')
  const [confirmingNewChat, setConfirmingNewChat] = useState(false)
  // 'chat' or 'search'. Both stay mounted, so switching never loses the chat or the results.
  const [view, setView] = useState('chat')
  const [searchRequest, setSearchRequest] = useState(null)
  const composer = useRef(null)
  const limits = requestLimits(cart.cart)
  // Phones: the cart and tracking panel live in a bottom sheet opened from the header.
  const isPhone = useMediaQuery(PHONE_QUERY)
  const [sheetOpen, setSheetOpen] = useState(false)
  const sheetOpener = useRef(null)
  usePageTitle(view === 'search' ? 'Search' : 'Chat')

  useEffect(() => {
    if (!isPhone) setSheetOpen(false)
  }, [isPhone])

  function openSearch(text) {
    setView('search')
    // A new object each time, so the same words can be searched again.
    if (text) setSearchRequest({ text })
  }

  async function send(text) {
    setView('chat')
    setDraft('')
    const ok = await chat.send(text)
    // Never resent automatically: on failure the text goes back in the box to send again by hand.
    if (!ok) setDraft((current) => current || text)
  }

  function reviewOrder() {
    // The approval card appears in the chat, so show it.
    setSheetOpen(false)
    setView('chat')
    chat.review()
  }

  function startNewChat() {
    setConfirmingNewChat(false)
    chat.reset()
    setDraft('')
    composer.current?.focus()
  }

  function onNewChat() {
    if (limits.length) setConfirmingNewChat(true)
    else startNewChat()
  }

  const hasConversation = chat.messages.length > 0 || chat.conversationId !== null
  const sheetState = sheetButton({ cart: cart.cart, order: tracked })
  const panel = onItsWay ? (
    <>
      <GroupSection />
      <TrackingPanel key={tracked.id} tracking={tracking} />
    </>
  ) : (
    <>
      <GroupSection />
      {tracked ? <OrderDoneBanner tracking={tracking} /> : null}
      <CartPanel
        profile={profile}
        locked={chat.running}
        onReview={reviewOrder}
        approvalPending={chat.activeApproval !== null}
        reviewing={chat.deciding === 'review'}
      />
    </>
  )

  return (
    <div className="flex h-dvh flex-col">
      <WorkspaceHeader
        address={address}
        onNewChat={onNewChat}
        newChatDisabled={chat.running || (!hasConversation && draft === '')}
        onSearch={openSearch}
        sheet={isPhone ? { state: sheetState, onOpen: () => setSheetOpen(true), buttonRef: sheetOpener } : null}
      />
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,1fr)_auto] lg:grid-cols-[minmax(0,65fr)_minmax(340px,35fr)] lg:grid-rows-1">
        <main className="flex min-h-0 min-w-0 flex-col" aria-label={view === 'search' ? 'Search' : 'Chat with Genie'}>
          <div className="min-h-0 flex-1 overflow-y-auto" hidden={view !== 'search'}>
            <SearchView request={searchRequest} onBack={() => setView('chat')} locked={chat.running} />
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto" hidden={view !== 'chat'}>
            {chat.messages.length ? (
              <ChatThread
                messages={chat.messages}
                running={chat.running}
                approval={{ active: chat.activeApproval, deciding: chat.deciding, onConfirm: chat.approve, onDecline: chat.decline }}
              />
            ) : (
              <EmptyChat
                profile={profile}
                onStarter={send}
                disabled={chat.running}
                onReview={reviewOrder}
                reviewDisabled={chat.activeApproval !== null || onItsWay}
              />
            )}
          </div>
          <Composer
            ref={composer}
            value={draft}
            onChange={setDraft}
            onSend={send}
            sending={chat.running}
            note={chat.running ? 'Genie is working on your last message…' : undefined}
          />
        </main>
        {isPhone ? null : (
          // A fixed height when stacked (tablets), so the chat above never jumps as the panel loads.
          <div className="flex h-[45dvh] min-h-0 flex-col border-t border-line lg:h-auto lg:border-t-0 [&>aside]:flex-1">
            {panel}
          </div>
        )}
      </div>
      {isPhone ? (
        <BottomSheet
          open={sheetOpen}
          onClose={() => setSheetOpen(false)}
          labelledBy={onItsWay ? 'tracking-title' : 'cart-title'}
          closeLabel={`Close ${sheetState.sheet.toLowerCase()}`}
        >
          {sheetOpen ? panel : null}
        </BottomSheet>
      ) : null}
      <OrderAnnouncer order={tracked} />
      <NewChatDialog open={confirmingNewChat} limits={limits} onCancel={() => setConfirmingNewChat(false)} onConfirm={startNewChat} />
    </div>
  )
}

export default function WorkspacePage() {
  usePageTitle('Chat')
  const { token } = useAuth()
  const data = useProfileData(token)
  if (data.status === 'loading') return <PageLoading label="Loading your workspace" />
  if (data.status === 'error') return <PageError title="Couldn't load your workspace" error={data.error} onRetry={data.reload} />
  return (
    <CartProvider>
      <GroupProvider>
        <Workspace profile={data.profile} addresses={data.addresses} />
      </GroupProvider>
    </CartProvider>
  )
}
