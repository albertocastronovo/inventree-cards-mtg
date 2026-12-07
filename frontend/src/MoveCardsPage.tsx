/**
 * "MtG: Move" page (/web/plugin/cards-mtg/move).
 *
 * Left: MtG stock (only cards and sealed products), filtered by location / text.
 * Right: a basket (kept in the browser) gathered from any number of locations,
 * moved to the destination in one go. ?from=<pk> / ?to=<pk> preset the locations.
 */
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Checkbox,
  Grid,
  Group,
  Loader,
  NumberInput,
  Pagination,
  Paper,
  ScrollArea,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
  Tooltip
} from '@mantine/core';
import { IconArrowRight, IconPlus, IconSearch, IconTrash, IconX } from '@tabler/icons-react';
import { useEffect, useState } from 'react';

import type { InvenTreePluginContext } from '@inventreedb/ui';

import {
  type LocationRef,
  type StockResponse,
  type StockRow,
  api,
  errorMessage,
  isCancel,
  paths,
  queryParam
} from './api';
import {
  CardThumbnail,
  FINISH_LABELS,
  InternalLink,
  LocationSelect,
  StockTable,
  formatPrice,
  formatQuantity,
  notifyError,
  notifySuccess,
  useDebounced,
  useStatus,
  useStoredState
} from './components';

const PAGE_SIZE = 50;

type BasketEntry = {
  pk: number;
  quantity: number;
  available: number;
  row: StockRow;
};

function Basket({
  ctx,
  entries,
  setEntries,
  destination,
  setDestination,
  mergeDefault,
  canMove,
  onMoved
}: {
  ctx: InvenTreePluginContext;
  entries: BasketEntry[];
  setEntries: (fn: (old: BasketEntry[]) => BasketEntry[]) => void;
  destination: LocationRef | null;
  setDestination: (value: LocationRef | null) => void;
  mergeDefault: boolean;
  canMove: boolean;
  onMoved: () => void;
}) {
  const [notes, setNotes] = useState('');
  const [merge, setMerge] = useState(mergeDefault);
  const [busy, setBusy] = useState(false);

  const quantity = entries.reduce((sum, e) => sum + e.quantity, 0);
  const value = entries.reduce(
    (sum, e) => sum + e.quantity * Number.parseFloat(e.row.unit_price || '0'),
    0
  );

  const update = (pk: number, qty: number) =>
    setEntries((old) =>
      old.map((e) => (e.pk === pk ? { ...e, quantity: Math.max(1, Math.min(qty, e.available)) } : e))
    );

  const remove = (pk: number) => setEntries((old) => old.filter((e) => e.pk !== pk));

  const move = () => {
    if (!destination) return;

    setBusy(true);

    api
      .move(ctx, {
        items: entries.map((e) => ({ pk: e.pk, quantity: e.quantity })),
        location: destination.pk,
        notes,
        merge
      })
      .then((result) => {
        notifySuccess(
          `Moved ${formatQuantity(quantity)} card${quantity === 1 ? '' : 's'}`,
          `to ${result.location.pathstring}` +
            (result.merged ? ` (${result.merged} merged with identical copies)` : '')
        );
        setEntries(() => []);
        setNotes('');
        onMoved();
      })
      .catch((err) => notifyError('Move failed', err))
      .finally(() => setBusy(false));
  };

  return (
    <Paper withBorder p='sm' radius='md'>
      <Stack gap='sm'>
        <Group justify='space-between'>
          <Title order={5}>Basket</Title>
          {entries.length > 0 && (
            <Button
              size='compact-xs'
              variant='subtle'
              color='gray'
              leftSection={<IconTrash size={12} />}
              onClick={() => setEntries(() => [])}
            >
              Empty
            </Button>
          )}
        </Group>

        {entries.length === 0 ? (
          <Text size='sm' c='dimmed'>
            Add cards from the list. The basket is kept while you switch between locations.
          </Text>
        ) : (
          <ScrollArea.Autosize mah={420}>
            <Stack gap={6}>
              {entries.map((entry) => (
                <Group key={entry.pk} gap='xs' wrap='nowrap' align='center'>
                  <CardThumbnail row={entry.row} size={28} />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <Text size='sm' truncate>
                      {entry.row.part.kind === 'printing' ? entry.row.part.card_name : entry.row.part.name}
                    </Text>
                    <Text size='xs' c='dimmed' truncate>
                      {entry.row.part.kind === 'printing'
                        ? `${entry.row.part.set.toUpperCase()} #${entry.row.part.collector_number} · `
                        : ''}
                      {entry.row.part.finish && entry.row.part.finish !== 'nonfoil'
                        ? `${FINISH_LABELS[entry.row.part.finish]} · `
                        : ''}
                      {entry.row.batch} · {entry.row.location?.name}
                    </Text>
                  </div>
                  <NumberInput
                    size='xs'
                    w={70}
                    min={1}
                    max={entry.available}
                    allowDecimal={false}
                    value={entry.quantity}
                    onChange={(v) => update(entry.pk, Number(v) || 1)}
                    aria-label='Quantity'
                  />
                  <Text size='xs' c='dimmed' w={34}>
                    /{formatQuantity(entry.available)}
                  </Text>
                  <ActionIcon variant='subtle' color='gray' onClick={() => remove(entry.pk)} aria-label='Remove'>
                    <IconX size={14} />
                  </ActionIcon>
                </Group>
              ))}
            </Stack>
          </ScrollArea.Autosize>
        )}

        {entries.length > 0 && (
          <Text size='sm'>
            {formatQuantity(quantity)} card{quantity === 1 ? '' : 's'} · {formatPrice(value)}
          </Text>
        )}

        <LocationSelect
          ctx={ctx}
          label='Destination'
          value={destination}
          onChange={setDestination}
          required
        />
        <TextInput
          label='Notes (stock history)'
          placeholder='e.g. "Built Izzet deck"'
          value={notes}
          onChange={(event) => setNotes(event.currentTarget.value)}
        />
        <Tooltip
          label='Copies with the same printing, finish and condition/language are combined into one stock item'
          withArrow
          multiline
          w={280}
        >
          <Checkbox
            label='Merge identical copies at the destination'
            checked={merge}
            onChange={(event) => setMerge(event.currentTarget.checked)}
          />
        </Tooltip>
        <Button
          leftSection={<IconArrowRight size={16} />}
          disabled={!destination || entries.length === 0 || !canMove}
          loading={busy}
          onClick={move}
        >
          {destination
            ? `Move ${formatQuantity(quantity)} card${quantity === 1 ? '' : 's'} to ${destination.name}`
            : 'Choose a destination'}
        </Button>
        {!canMove && (
          <Text size='xs' c='orange'>
            You need the "Stock: change" permission to move cards.
          </Text>
        )}
      </Stack>
    </Paper>
  );
}

function MoveCardsPage({ ctx }: { ctx: InvenTreePluginContext }) {
  const { status, error } = useStatus(ctx);

  const [source, setSource] = useStoredState<LocationRef | null>('move-source', null);
  const [destination, setDestination] = useStoredState<LocationRef | null>('move-destination', null);
  const [basket, setBasket] = useStoredState<BasketEntry[]>('move-basket', []);
  const [cascade, setCascade] = useStoredState<boolean>('move-cascade', true);
  const [kind, setKind] = useState<string | null>(null);
  const [finish, setFinish] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState<StockResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [listError, setListError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  const query = useDebounced(search, 300);

  // ?from= / ?to= preset the locations
  useEffect(() => {
    const from = queryParam('from');
    const to = queryParam('to');

    if (from) api.location(ctx, from).then(setSource).catch(() => undefined);
    if (to) api.location(ctx, to).then(setDestination).catch(() => undefined);
  }, []);

  useEffect(() => setPage(1), [source?.pk, cascade, kind, finish, query, destination?.pk]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);

    api
      .stock(
        ctx,
        {
          location: source?.pk,
          cascade,
          exclude_location: destination?.pk,
          kind,
          finish,
          search: query,
          limit: PAGE_SIZE,
          offset: (page - 1) * PAGE_SIZE
        },
        controller.signal
      )
      .then((result) => {
        setData(result);
        setListError('');
      })
      .catch((err) => {
        if (!isCancel(err)) setListError(errorMessage(err));
      })
      .finally(() => setLoading(false));

    return () => controller.abort();
  }, [source?.pk, cascade, kind, finish, query, destination?.pk, page, reloadKey]);

  if (error) return <Alert color='red' title='MtG Cards'>{error}</Alert>;
  if (!status) return <Loader />;

  if (!status.permissions.can_view_stock) {
    return <Alert color='orange'>You need the "Stock: view" permission to see the cards.</Alert>;
  }

  const inBasket = new Map(basket.map((e) => [e.pk, e]));

  const addToBasket = (rows: StockRow[], all: boolean) =>
    setBasket((old) => {
      const entries = [...old];

      for (const row of rows) {
        const index = entries.findIndex((e) => e.pk === row.pk);

        if (index >= 0) {
          const entry = entries[index];
          entries[index] = {
            ...entry,
            row,
            available: row.quantity,
            quantity: all ? row.quantity : Math.min(entry.quantity + 1, row.quantity)
          };
        } else {
          entries.push({ pk: row.pk, row, available: row.quantity, quantity: all ? row.quantity : 1 });
        }
      }

      return entries;
    });

  const rows = data?.results ?? [];

  return (
    <Stack gap='sm'>
      <Group justify='space-between'>
        <Title order={3}>Move Magic: The Gathering cards</Title>
        <InternalLink ctx={ctx} to={paths.add(source?.pk)}>
          Add cards…
        </InternalLink>
      </Group>

      <Grid gap='md'>
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Paper withBorder p='sm' radius='md'>
            <Stack gap='sm'>
              <Group align='flex-end' gap='sm' wrap='wrap'>
                <LocationSelect
                  ctx={ctx}
                  label='From'
                  placeholder='All locations'
                  value={source}
                  onChange={setSource}
                  allowStructural
                  allowCreate={false}
                  w={320}
                />
                <Switch
                  label='Include sublocations'
                  checked={cascade}
                  onChange={(event) => setCascade(event.currentTarget.checked)}
                  mb={8}
                />
                <TextInput
                  label='Search'
                  placeholder='Name, set, NM-EN…'
                  leftSection={<IconSearch size={14} />}
                  value={search}
                  onChange={(event) => setSearch(event.currentTarget.value)}
                  w={220}
                />
                <Select
                  label='Type'
                  placeholder='All'
                  clearable
                  data={[
                    { value: 'card', label: 'Cards' },
                    { value: 'sealed', label: 'Sealed' }
                  ]}
                  value={kind}
                  onChange={setKind}
                  w={110}
                />
                <Select
                  label='Finish'
                  placeholder='All'
                  clearable
                  data={status.choices.finishes}
                  value={finish}
                  onChange={setFinish}
                  w={120}
                />
              </Group>

              {listError && <Alert color='red'>{listError}</Alert>}

              <Group justify='space-between'>
                <Group gap='xs'>
                  {loading && <Loader size='xs' />}
                  {data && (
                    <Text size='sm' c='dimmed'>
                      {data.count} stock item{data.count === 1 ? '' : 's'} ·{' '}
                      {formatQuantity(data.totals.quantity)} cards · {formatPrice(data.totals.value)}
                      {destination ? ` (excluding ${destination.name})` : ''}
                    </Text>
                  )}
                </Group>
                <Button
                  size='xs'
                  variant='light'
                  leftSection={<IconPlus size={14} />}
                  disabled={rows.length === 0}
                  onClick={() => addToBasket(rows, true)}
                >
                  Add all shown to basket
                </Button>
              </Group>

              <StockTable
                ctx={ctx}
                rows={rows}
                empty={loading ? 'Loading…' : 'No MtG stock matches the filters'}
                actions={(row) => {
                  const entry = inBasket.get(row.pk);

                  return (
                    <Group gap={4} wrap='nowrap' justify='flex-end'>
                      {entry && (
                        <Badge size='sm' variant='light'>
                          {formatQuantity(entry.quantity)} in basket
                        </Badge>
                      )}
                      <Tooltip label='Add one copy' withArrow>
                        <Button
                          size='compact-xs'
                          variant='light'
                          disabled={!!entry && entry.quantity >= row.quantity}
                          onClick={() => addToBasket([row], false)}
                        >
                          +1
                        </Button>
                      </Tooltip>
                      {row.quantity > 1 && (
                        <Tooltip label='Add all copies' withArrow>
                          <Button size='compact-xs' variant='light' onClick={() => addToBasket([row], true)}>
                            All
                          </Button>
                        </Tooltip>
                      )}
                    </Group>
                  );
                }}
              />

              {data && data.count > PAGE_SIZE && (
                <Group justify='center'>
                  <Pagination
                    size='sm'
                    total={Math.ceil(data.count / PAGE_SIZE)}
                    value={page}
                    onChange={setPage}
                  />
                </Group>
              )}
            </Stack>
          </Paper>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 4 }}>
          <div style={{ position: 'sticky', top: 10 }}>
            <Basket
              ctx={ctx}
              entries={basket}
              setEntries={setBasket}
              destination={destination}
              setDestination={setDestination}
              mergeDefault={status.defaults.merge_on_move}
              canMove={status.permissions.can_move}
              onMoved={() => setReloadKey((k) => k + 1)}
            />
          </div>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}

/**
 * Called by InvenTree to render the page.
 */
export function RenderMovePage(context: InvenTreePluginContext) {
  return <MoveCardsPage ctx={context} />;
}
