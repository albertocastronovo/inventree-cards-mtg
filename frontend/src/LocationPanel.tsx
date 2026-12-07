/**
 * "MtG" panel on stock location pages: the cards in this binder / box / deck,
 * with their value, and an inline move of the selected stock items.
 */
import {
  Alert,
  Button,
  Group,
  Loader,
  Pagination,
  Select,
  Stack,
  Switch,
  Text,
  TextInput
} from '@mantine/core';
import { IconArrowRight, IconArrowsExchange, IconPlus, IconSearch } from '@tabler/icons-react';
import { useEffect, useState } from 'react';

import type { InvenTreePluginContext } from '@inventreedb/ui';

import { type LocationRef, type StockResponse, api, errorMessage, isCancel, paths } from './api';
import {
  LocationSelect,
  StockTable,
  formatPrice,
  formatQuantity,
  notifyError,
  notifySuccess,
  useDebounced
} from './components';

const PAGE_SIZE = 50;

type PanelContext = { location: number; can_move: boolean };

function LocationPanel({ ctx }: { ctx: InvenTreePluginContext }) {
  const info: PanelContext = ctx.context ?? { location: Number(ctx.id), can_move: false };

  const [cascade, setCascade] = useState(true);
  const [search, setSearch] = useState('');
  const [ordering, setOrdering] = useState<string>('name');
  const [page, setPage] = useState(1);
  const [data, setData] = useState<StockResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [destination, setDestination] = useState<LocationRef | null>(null);
  const [busy, setBusy] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const query = useDebounced(search, 300);

  useEffect(() => setPage(1), [cascade, query, ordering]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);

    api
      .stock(
        ctx,
        {
          location: info.location,
          cascade,
          search: query,
          ordering,
          limit: PAGE_SIZE,
          offset: (page - 1) * PAGE_SIZE
        },
        controller.signal
      )
      .then((result) => {
        setData(result);
        setError('');
        // Keep only selected rows which are still shown
        setSelected((old) => new Set(result.results.filter((r) => old.has(r.pk)).map((r) => r.pk)));
      })
      .catch((err) => {
        if (!isCancel(err)) setError(errorMessage(err));
      })
      .finally(() => setLoading(false));

    return () => controller.abort();
  }, [info.location, cascade, query, ordering, page, reloadKey]);

  const rows = data?.results ?? [];
  const chosen = rows.filter((r) => selected.has(r.pk));
  const chosenQuantity = chosen.reduce((sum, r) => sum + r.quantity, 0);

  const select = (pks: number[], checked: boolean) =>
    setSelected((old) => {
      const next = new Set(old);
      pks.forEach((pk) => (checked ? next.add(pk) : next.delete(pk)));
      return next;
    });

  const move = () => {
    if (!destination || chosen.length === 0) return;

    setBusy(true);

    api
      .move(ctx, {
        items: chosen.map((r) => ({ pk: r.pk, quantity: r.quantity })),
        location: destination.pk
      })
      .then((result) => {
        notifySuccess(
          `Moved ${formatQuantity(chosenQuantity)} card${chosenQuantity === 1 ? '' : 's'}`,
          `to ${result.location.pathstring}`
        );
        setSelected(new Set());
        setReloadKey((k) => k + 1);
        ctx.reloadContent?.();
      })
      .catch((err) => notifyError('Move failed', err))
      .finally(() => setBusy(false));
  };

  return (
    <Stack gap='sm'>
      <Group justify='space-between' wrap='wrap'>
        <Group gap='sm' align='flex-end'>
          <TextInput
            placeholder='Search: name, set, NM-EN…'
            leftSection={<IconSearch size={14} />}
            value={search}
            onChange={(event) => setSearch(event.currentTarget.value)}
            w={240}
          />
          <Select
            data={[
              { value: 'name', label: 'Sort by name' },
              { value: 'location', label: 'Sort by location' },
              { value: 'quantity', label: 'Sort by quantity' },
              { value: 'recent', label: 'Recently added' }
            ]}
            value={ordering}
            onChange={(value) => setOrdering(value || 'name')}
            allowDeselect={false}
            w={170}
          />
          <Switch
            label='Include sublocations'
            checked={cascade}
            onChange={(event) => setCascade(event.currentTarget.checked)}
            mb={8}
          />
        </Group>
        <Group gap='xs'>
          <Button
            size='xs'
            variant='light'
            leftSection={<IconPlus size={14} />}
            onClick={() => ctx.navigate(paths.add(info.location))}
          >
            Add cards here
          </Button>
          <Button
            size='xs'
            variant='light'
            leftSection={<IconArrowsExchange size={14} />}
            onClick={() => ctx.navigate(paths.move({ to: info.location }))}
          >
            Bring cards here
          </Button>
          <Button
            size='xs'
            variant='light'
            leftSection={<IconArrowRight size={14} />}
            onClick={() => ctx.navigate(paths.move({ from: info.location }))}
          >
            Move cards out
          </Button>
        </Group>
      </Group>

      {error && <Alert color='red'>{error}</Alert>}

      <Group gap='xs'>
        {loading && <Loader size='xs' />}
        {data && (
          <Text size='sm'>
            <b>{formatQuantity(data.totals.quantity)}</b> cards in {data.count} stock item
            {data.count === 1 ? '' : 's'} · value <b>{formatPrice(data.totals.value)}</b>
          </Text>
        )}
      </Group>

      {info.can_move && chosen.length > 0 && (
        <Group gap='sm' align='flex-end'>
          <LocationSelect
            ctx={ctx}
            label={`Move ${chosen.length} selected (${formatQuantity(chosenQuantity)} cards) to`}
            value={destination}
            onChange={setDestination}
            w={360}
          />
          <Button
            leftSection={<IconArrowRight size={16} />}
            disabled={!destination || destination.pk === info.location}
            loading={busy}
            onClick={move}
          >
            Move
          </Button>
        </Group>
      )}

      <StockTable
        ctx={ctx}
        rows={rows}
        showLocation={cascade}
        selected={info.can_move ? selected : undefined}
        onSelect={info.can_move ? select : undefined}
        empty={loading ? 'Loading…' : 'No MtG cards in this location'}
      />

      {data && data.count > PAGE_SIZE && (
        <Group justify='center'>
          <Pagination size='sm' total={Math.ceil(data.count / PAGE_SIZE)} value={page} onChange={setPage} />
        </Group>
      )}
    </Stack>
  );
}

/**
 * Called by InvenTree to render the panel content.
 */
export function RenderLocationPanel(context: InvenTreePluginContext) {
  return <LocationPanel ctx={context} />;
}
